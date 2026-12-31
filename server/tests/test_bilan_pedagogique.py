"""Bilan pédagogique trimestriel : évaluations, synthèse (heures dues d'après
l'emploi du temps, fiches de suivi, absences), sanctions du conseil, filières,
avis, document Word, droits."""
from datetime import date, time

from extensions import db
from models.bilan_models import JourNonTravaille
from models.emploi_du_temps_models import CreneauHoraire, Horaire
from models.evaluation_models import Note
from models.inscription_models import Eleve, Inscription
from models.notification_models import Notification
from models.structure_models import Sequence, Trimestre


def _eleve(monde, nom, valeur, sexe='M'):
    e = Eleve(etablissement_id=monde.etab_id, matricule=f'M-{nom}', nom=nom, prenom='X', sexe=sexe,
              lieu_naissance='Douala', parent_id=monde.parent_id)
    db.session.add(e)
    db.session.flush()
    i = Inscription(eleve_id=e.id, classe_id=monde.classe_id, annee_scolaire_id=monde.annee_id,
                    date_inscription=date(2026, 9, 1))
    db.session.add(i)
    db.session.flush()
    if valeur is not None:
        db.session.add(Note(inscription_id=i.id, matiere_classe_id=monde.mc_id, sequence_id=monde.sequence_id,
                            valeur=valeur))
    return i


def _peupler(monde):
    """Élève du socle (F) : 15 ; Bas (M) : 5 ; Moyen (F) : 12 ; Absent (M) : pas de note."""
    db.session.add(Note(inscription_id=monde.inscription_id, matiere_classe_id=monde.mc_id,
                        sequence_id=monde.sequence_id, valeur=15))
    bas = _eleve(monde, 'Bas', 5)
    _eleve(monde, 'Moyen', 12, sexe='F')
    _eleve(monde, 'Absent', None)
    # Trimestre de 4 semaines (du lundi 7 au samedi 3 octobre 2026), un cours de 2 h le lundi.
    t = db.session.get(Trimestre, monde.trimestre_id)
    t.date_debut, t.date_fin = date(2026, 9, 7), date(2026, 10, 3)
    creneau = CreneauHoraire(etablissement_id=monde.etab_id, libelle='8h-10h', heure_debut=time(8), heure_fin=time(10))
    db.session.add(creneau)
    db.session.flush()
    db.session.add(Horaire(matiere_classe_id=monde.mc_id, annee_scolaire_id=monde.annee_id, jour_semaine='Lundi',
                           creneau_id=creneau.id))
    db.session.commit()
    monde.creneau_id = creneau.id
    return bas


def _url(monde, route=''):
    return f"/api/bilan/{route}?annee_scolaire_id={monde.annee_id}&trimestre_id={monde.trimestre_id}"


def test_evaluations_et_commentaire(monde, connecter):
    bas = _peupler(monde)
    admin = connecter(monde.admin_compte)
    data = admin.get(_url(monde)).get_json()
    ligne = data['evaluations']['niveaux'][0]['lignes'][0]
    assert ligne['inscrits'] == {'G': 2, 'F': 2, 'T': 4}
    assert ligne['presents'] == {'G': 1, 'F': 2, 'T': 3}
    assert ligne['moyens'] == {'G': 0, 'F': 2, 'T': 2}
    assert ligne['taux']['T'] == 66.67 and ligne['taux']['G'] == 0
    assert ligne['moyenne'] == 10.66 and ligne['pn'] == 15 and ligne['dn'] == 5
    # Moyenne de 5 : blâme de travail proposé, aucune sanction de conduite sans conseil.
    assert ligne['bt'] == 1 and ligne['bc'] == 0
    resume = data['evaluations']['resume']
    assert resume['dn_eleve']['nom'].startswith('BAS')
    c = data['commentaire']
    assert c['style'] == 'courant' and not c['retouche']
    assert '66,67 %' in c['texte'] and 'filles' in c['texte'].lower()
    assert c['variantes']['soutenu'][0].startswith("Il ressort")
    assert len({c['variantes'][s][f] for s in ('courant', 'soutenu') for f in (0, 1)}) == 4

    # Choix du style et retouche du texte.
    assert admin.put(f"/api/bilan/{monde.trimestre_id}/commentaire", json={'style': 'soutenu', 'formule': 1}).status_code == 200
    data = admin.get(_url(monde)).get_json()
    assert data['commentaire']['texte'] == data['commentaire']['variantes']['soutenu'][1]
    admin.put(f"/api/bilan/{monde.trimestre_id}/commentaire", json={'texte': 'Texte du proviseur.'})
    assert admin.get(_url(monde)).get_json()['commentaire']['texte'] == 'Texte du proviseur.'

    # Sanctions validées en conseil : elles remplacent la proposition.
    censeur = connecter(monde.censeur_compte)
    rep = censeur.get(f"/api/conseil/sanctions?classe_id={monde.classe_id}&trimestre_id={monde.trimestre_id}")
    eleves = rep.get_json()['eleves']
    assert next(e for e in eleves if e['inscription_id'] == bas.id)['travail_propose'] == 'blame'
    corps = {'classe_id': monde.classe_id, 'trimestre_id': monde.trimestre_id,
             'eleves': [{'inscription_id': e['inscription_id'], 'travail': e['travail'],
                         'conduite': 'avertissement' if e['inscription_id'] == bas.id else None} for e in eleves]}
    assert censeur.put('/api/conseil/sanctions', json=corps).status_code == 200
    data = admin.get(_url(monde)).get_json()
    ligne = data['evaluations']['niveaux'][0]['lignes'][0]
    assert ligne['avc'] == 1 and ligne['bt'] == 1
    assert next(e for e in data['etapes'] if e['cle'] == 'sanctions')['etat'] == 'ok'


def _fiche(monde, trimestre_id=None, matiere_id=None):
    return {'trimestre_id': trimestre_id or monde.trimestre_id, 'matiere_id': matiere_id or monde.matiere_id,
            'filiere_id': 0}


def _url_fiche(monde, **kw):
    f = _fiche(monde, **kw)
    return f"/api/fiches-suivi/fiche?trimestre_id={f['trimestre_id']}&matiere_id={f['matiere_id']}&filiere_id=0"


def _saisir(client, monde, valeurs, **kw):
    fiche = client.get(_url_fiche(monde, **kw)).get_json()
    niveau = fiche['lignes'][0]['cle']
    rep = None
    for champ, valeur in valeurs.items():
        rep = client.put('/api/fiches-suivi/fiche', json={**_fiche(monde, **kw), 'niveau_cle': niveau, 'champ': champ,
                                                           'valeur': valeur})
        assert rep.status_code == 200, rep.get_json()
    return rep.get_json()


def _animateur(client, monde, matiere_ids=None):
    rep = client.put(f"/api/bilan/configuration/animateurs/{monde.enseignant_id}",
                     json={'matiere_ids': matiere_ids or [monde.matiere_id]})
    assert rep.status_code == 200, rep.get_json()
    return rep.get_json()


def test_fiche_de_suivi_et_synthese(monde, connecter):
    _peupler(monde)
    # Lundi 21 septembre férié : 3 lundis de cours sur 4.
    db.session.add(JourNonTravaille(annee_scolaire_id=monde.annee_id, date=date(2026, 9, 21), libelle='Férié'))
    db.session.commit()
    admin = connecter(monde.admin_compte)
    prof = connecter(monde.enseignant_compte)
    assert not prof.get('/api/auth/me').get_json().get('est_animateur')
    config = _animateur(admin, monde)
    assert config['animateurs'][0]['matieres'][0]['id'] == monde.matiere_id and not config['sans_animateur']
    assert prof.get('/api/auth/me').get_json()['est_animateur']

    # Le censeur signale le cours manqué du lundi 14 septembre (2 h).
    censeur = connecter(monde.censeur_compte)
    cours = censeur.get(f"/api/absences-enseignants/cours?annee_scolaire_id={monde.annee_id}"
                        f"&enseignant_id={monde.enseignant_id}&date=2026-09-14").get_json()
    assert len(cours['cours']) == 1 and cours['cours'][0]['heures'] == 2
    rep = censeur.post('/api/absences-enseignants/', json={
        'annee_scolaire_id': monde.annee_id, 'enseignant_id': monde.enseignant_id, 'date': '2026-09-14',
        'cours': [{'matiere_classe_id': monde.mc_id, 'creneau_id': monde.creneau_id}], 'justifiee': False})
    assert rep.status_code == 201 and rep.get_json()['heures'] == 2

    # Fiche pré-remplie : heures (emploi du temps - absences), effectif, réussite.
    liste = prof.get(f"/api/fiches-suivi/?trimestre_id={monde.trimestre_id}").get_json()
    assert liste['resume'] == {'completes': 0, 'total': 1} and liste['matieres'][0]['fiches'][0]['etat'] == 'vide'
    fiche = prof.get(_url_fiche(monde)).get_json()
    l = fiche['lignes'][0]
    assert l['proposes']['heures_dues'] == 6 and l['proposes']['heures_faites'] == 4
    assert l['valeurs']['effectif'] == 1 and l['valeurs']['en_poste'] == 1
    assert l['composes'] == 3 and l['reussis'] == 2 and l['taux']['reussite'] == 66.67
    assert set(l['a_remplir']) == {'lecons_prevues', 'lecons_faites', 'tp_prevus', 'tp_faits'}

    fiche = _saisir(prof, monde, {'lecons_prevues': 20, 'lecons_faites': 8, 'lecons_dig_prevues': 2,
                                  'lecons_dig_faites': 1, 'tp_prevus': 4, 'tp_faits': 1})
    assert fiche['etat'] == 'complete' and fiche['total']['taux']['lecons'] == 40 and fiche['modifie_par']
    # Incohérence refusée : plus de leçons digitalisées que de leçons.
    niveau = fiche['lignes'][0]['cle']
    rep = prof.put('/api/fiches-suivi/fiche', json={**_fiche(monde), 'niveau_cle': niveau,
                                                     'champ': 'lecons_dig_faites', 'valeur': 9})
    assert rep.status_code == 400 and 'dépasser' in rep.get_json()['erreur']
    assert prof.put('/api/fiches-suivi/fiche', json={**_fiche(monde), 'niveau_cle': niveau, 'champ': 'tp_faits',
                                                      'valeur': 'abc'}).status_code == 400
    assert prof.get(_url_fiche(monde)).get_json()['lignes'][0]['valeurs']['lecons_dig_faites'] == 1

    data = censeur.get(_url(monde)).get_json()
    ligne = data['synthese']['blocs'][0]['lignes'][0]
    v = ligne['valeurs']
    assert v['heures_dues'] == 6 and v['heures_faites'] == 4 and ligne['taux']['heures'] == 66.7
    assert v['lecons_prevues'] == 20 and v['lecons_faites'] == 8 and ligne['taux']['lecons'] == 40
    assert v['effectif'] == 1 and v['en_poste'] == 1 and ligne['taux']['assiduite'] == 100
    assert ligne['composes'] == 3 and ligne['reussis'] == 2
    assert ligne['fiches'] == {'completes': 1, 'total': 1, 'liens': [
        {'matiere_id': monde.matiere_id, 'filiere_id': None, 'filiere': None, 'etat': 'complete'}]}
    assert data['synthese']['total']['taux']['reussite'] == 66.67
    assert next(e for e in data['etapes'] if e['cle'] == 'fiches')['etat'] == 'ok'
    # Analyse dans l'ordre du document.
    cles = [i['cle'] for i in data['analyse']['indicateurs']]
    assert cles == ['heures', 'programmes', 'lecons_digitalisees', 'tp', 'tp_digitalises', 'assiduite']

    # Heures dues corrigées sur la fiche, puis retour à la valeur proposée.
    _saisir(censeur, monde, {'heures_dues': '10,5'})
    assert censeur.get(_url(monde)).get_json()['synthese']['blocs'][0]['lignes'][0]['valeurs']['heures_dues'] == 10.5
    _saisir(censeur, monde, {'heures_dues': None})
    assert censeur.get(_url(monde)).get_json()['synthese']['blocs'][0]['lignes'][0]['valeurs']['heures_dues'] == 6
    # Enseignant absent de son poste.
    _saisir(censeur, monde, {'en_poste': 0})
    assiduite = censeur.get(_url(monde)).get_json()['analyse']['indicateurs'][-1]
    assert assiduite['valeur'] == 0 and assiduite['etat'] == 'retard_important'

    # Pas de TP dans cette matière : les cases TP ne sont plus demandées.
    rep = prof.put('/api/fiches-suivi/fiche/sans-tp', json={**_fiche(monde), 'sans_tp': True})
    assert rep.status_code == 200
    l = rep.get_json()['lignes'][0]
    assert l['valeurs']['tp_prevus'] is None and 'tp_faits' not in l['a_remplir']

    # Texte d'analyse retouché.
    censeur.put(f"/api/bilan/{monde.trimestre_id}/analyse", json={'cle': 'heures', 'texte': 'Bon rythme.'})
    ind = next(i for i in censeur.get(_url(monde)).get_json()['analyse']['indicateurs'] if i['cle'] == 'heures')
    assert ind['texte'] == 'Bon rythme.' and ind['retouche']


def test_fiches_par_trimestre(monde, connecter):
    """Les « prévu » sont repris au trimestre suivant ; les « fait » sont à mettre à jour."""
    _peupler(monde)
    s = db.session.get(Sequence, monde.sequence_id)
    s.etat_saisie = 'cloturee'
    t2 = Trimestre(annee_scolaire_id=monde.annee_id, libelle='T2', date_debut=date(2026, 10, 5),
                   date_fin=date(2026, 12, 19))
    db.session.add(t2)
    db.session.flush()
    db.session.add(Sequence(trimestre_id=t2.id, libelle='Seq3'))
    db.session.commit()
    admin = connecter(monde.admin_compte)
    censeur = connecter(monde.censeur_compte)
    _saisir(censeur, monde, {'lecons_prevues': 20, 'lecons_faites': 6})
    periodes = censeur.get('/api/fiches-suivi/trimestres').get_json()
    assert periodes['annee_id'] == monde.annee_id and [t['id'] for t in periodes['trimestres']] == [monde.trimestre_id, t2.id]
    assert periodes['courant'] in (monde.trimestre_id, t2.id)

    fiche = censeur.get(_url_fiche(monde, trimestre_id=t2.id)).get_json()
    l = fiche['lignes'][0]
    assert l['valeurs']['lecons_prevues'] == 20 and l['saisies']['lecons_prevues'] is None
    assert l['proposes']['lecons_faites'] == 6 and 'lecons_faites' in l['a_remplir']
    url_t2 = f"/api/bilan/?annee_scolaire_id={monde.annee_id}&trimestre_id={t2.id}"
    data = admin.get(url_t2).get_json()
    assert data['synthese']['blocs'][0]['lignes'][0]['valeurs']['lecons_faites'] == 6
    assert next(e for e in data['etapes'] if e['cle'] == 'fiches')['etat'] == 'warn'

    _saisir(censeur, monde, {'lecons_faites': 14}, trimestre_id=t2.id)
    ligne = admin.get(url_t2).get_json()['synthese']['blocs'][0]['lignes'][0]
    assert ligne['valeurs']['lecons_faites'] == 14 and ligne['taux']['lecons'] == 70
    assert admin.get(_url(monde)).get_json()['synthese']['blocs'][0]['lignes'][0]['valeurs']['lecons_faites'] == 6


def test_classes_sans_le_cycle(monde, connecter):
    """« COME 1 » et non « Premier cycle COME 1 », à l'écran et dans le Word."""
    import io
    import json
    import zipfile
    from models.structure_models import Classe
    _peupler(monde)
    classe = db.session.get(Classe, monde.classe_id)
    classe.option = 'COME 1'
    classe.cycle.libelle = 'Premier cycle'
    db.session.commit()
    admin = connecter(monde.admin_compte)
    texte = json.dumps(admin.get(_url(monde)).get_json(), ensure_ascii=False)
    assert 'COME 1' in texte and 'Premier cycle' not in texte
    xml = zipfile.ZipFile(io.BytesIO(admin.get(_url(monde, 'docx')).data)).read('word/document.xml').decode()
    assert 'COME 1' in xml and 'Premier cycle' not in xml
    # Le bilan ne contient aucune fiche de suivi ; sommaire, pages numérotées, Times New Roman.
    assert 'ANNEXE' not in xml and 'MATIÈRE / DISCIPLINE' not in xml
    assert 'SOMMAIRE' in xml and 'TOC \\f' in xml
    from models.pedagogie_models import Matiere
    libelle = db.session.get(Matiere, monde.matiere_id).libelle
    # Les fiches sont un document à part, regroupées par matière (une seule classe,
    # sans filière : pas de bandeau ni « Total niveau »), sans rien du bilan.
    rep = admin.get(f"/api/fiches-suivi/docx?trimestre_id={monde.trimestre_id}")
    assert rep.status_code == 200 and 'fiches_suivi_' in rep.headers['Content-Disposition']
    xml = zipfile.ZipFile(io.BytesIO(rep.data)).read('word/document.xml').decode()
    assert 'COME 1' in xml and 'Premier cycle' not in xml and 'ANNEXE' in xml
    assert 'SOMMAIRE' not in xml and 'BILAN DES' not in xml and "AVIS DU CHEF" not in xml
    assert 'MATIÈRE / DISCIPLINE : ' in xml and f'TOTAL {libelle.upper()}' in xml
    assert 'Total niveau' not in xml and 'Spécialité / Classe' not in xml
    docx = zipfile.ZipFile(io.BytesIO(admin.get(_url(monde, 'docx')).data))
    assert 'Times New Roman' in docx.read('word/styles.xml').decode()
    pieds = [n for n in docx.namelist() if n.startswith('word/footer')]
    assert any(' PAGE ' in docx.read(n).decode() for n in pieds)
    for url in (_url_fiche(monde), f"/api/fiches-suivi/?trimestre_id={monde.trimestre_id}",
                f"/api/conseil/sanctions?classe_id={monde.classe_id}&trimestre_id={monde.trimestre_id}",
                f"/api/absences-enseignants/cours?annee_scolaire_id={monde.annee_id}"
                f"&enseignant_id={monde.enseignant_id}&date=2026-09-14"):
        texte = json.dumps(admin.get(url).get_json(), ensure_ascii=False)
        assert 'Premier cycle' not in texte, url


def test_filieres_et_blocs(monde, connecter):
    from models.pedagogie_models import Matiere
    from models.structure_models import Classe, Cycle
    _peupler(monde)
    admin = connecter(monde.admin_compte)
    cycle = Cycle(etablissement_id=monde.etab_id, libelle='Premier cycle')
    db.session.add(cycle)
    db.session.flush()
    maco = Classe(etablissement_id=monde.etab_id, cycle_id=cycle.id, option='MACO 2')
    db.session.add(maco)
    db.session.commit()
    rep = admin.post('/api/bilan/configuration/filieres', json={'code': 'maco', 'libelle': 'Maçonnerie',
                                                                 'regroupement': 'indus'})
    assert rep.status_code == 201 and rep.get_json()['classes_rattachees'] == 1
    assert db.session.get(Classe, maco.id).filiere_id == rep.get_json()['id']
    # La classe du socle (6e) reste sans filière ; sa matière, générale, va dans le bloc ESG.
    data = admin.get(_url(monde)).get_json()
    assert data['synthese']['avec_filieres'] and data['synthese']['blocs'][0]['code'] == 'ESG'
    # Professionnelle : comptée dans la filière de sa classe (ici aucune) -> bloc « sans filière ».
    assert admin.put(f"/api/bilan/configuration/matieres/{monde.matiere_id}",
                     json={'type_enseignement': 'professionnel'}).status_code == 200
    data = admin.get(_url(monde)).get_json()
    assert [b['cle'] for b in data['synthese']['blocs']] == ['sans']
    assert db.session.get(Matiere, monde.matiere_id).type_enseignement == 'professionnel'
    # Le censeur lit la configuration mais ne la modifie pas.
    censeur = connecter(monde.censeur_compte)
    assert censeur.get(f"/api/bilan/configuration?annee_scolaire_id={monde.annee_id}").status_code == 200
    assert censeur.post('/api/bilan/configuration/filieres', json={'code': 'ESF'}).status_code == 403


def test_avis_document_word_et_relance(monde, connecter):
    _peupler(monde)
    admin = connecter(monde.admin_compte)
    censeur = connecter(monde.censeur_compte)
    corps = {'raisons': ['le manque de manuels', '  '], 'mesures': ['cours de remise à niveau']}
    assert censeur.put(f"/api/bilan/{monde.trimestre_id}/avis", json=corps).status_code == 403
    assert admin.put(f"/api/bilan/{monde.trimestre_id}/avis", json=corps).status_code == 200
    data = admin.get(_url(monde)).get_json()
    assert data['avis']['raisons'] == ['le manque de manuels'] and data['avis']['intro'].startswith('Le taux de réussite')
    assert next(e for e in data['etapes'] if e['cle'] == 'avis')['etat'] == 'ok'

    rep = admin.get(_url(monde, 'docx'))
    assert rep.status_code == 200 and rep.data[:2] == b'PK'
    assert 'attachment' in rep.headers['Content-Disposition']

    # Fiche incomplète : sans animateur, personne à relancer ; puis l'animateur est relancé (une fois par jour).
    assert admin.post(f"/api/bilan/{monde.trimestre_id}/relancer", json={}).get_json() == {
        'relances': 0, 'sans_compte': 0, 'sans_animateur': 1}
    _animateur(admin, monde)
    assert admin.post(f"/api/bilan/{monde.trimestre_id}/relancer", json={}).get_json()['relances'] == 1
    assert admin.post(f"/api/bilan/{monde.trimestre_id}/relancer", json={}).get_json()['relances'] == 0
    assert Notification.query.filter_by(type='relance_fiche_suivi').one().lien == '/fiches-suivi'
    # Annexe seule, depuis la fiche.
    rep = admin.get(_url_fiche(monde).replace('/fiche?', '/fiche/docx?'))
    assert rep.status_code == 200 and rep.data[:2] == b'PK'


def test_droits(monde, connecter):
    _peupler(monde)
    prof = connecter(monde.enseignant_compte)
    assert prof.get(_url(monde)).status_code == 403
    assert prof.get('/api/absences-enseignants/?annee_scolaire_id=1').status_code == 403
    from models.pedagogie_models import Enseignant, MatiereClasse, Matiere
    autre = Enseignant(etablissement_id=monde.etab_id, nom='Autre', prenom='Prof',
                       departement_id=db.session.get(Enseignant, monde.enseignant_id).departement_id,
                       grade_id=db.session.get(Enseignant, monde.enseignant_id).grade_id)
    m = Matiere(etablissement_id=monde.etab_id, libelle='Anglais', groupe_id=db.session.get(Matiere, monde.matiere_id).groupe_id)
    db.session.add_all([autre, m])
    db.session.flush()
    mc = MatiereClasse(classe_id=monde.classe_id, matiere_id=m.id, enseignant_id=autre.id, coefficient=2)
    db.session.add(mc)
    db.session.commit()
    # Pas animateur : aucune fiche.
    assert prof.get(f"/api/fiches-suivi/docx?trimestre_id={monde.trimestre_id}").status_code == 403
    assert prof.get(f"/api/fiches-suivi/?trimestre_id={monde.trimestre_id}").status_code == 403
    admin = connecter(monde.admin_compte)
    _animateur(admin, monde)
    # Animateur de sa matière seulement : il ne voit ni ne remplit l'anglais.
    liste = prof.get(f"/api/fiches-suivi/?trimestre_id={monde.trimestre_id}").get_json()
    assert [x['matiere']['id'] for x in liste['matieres']] == [monde.matiere_id]
    assert prof.get(_url_fiche(monde, matiere_id=m.id)).status_code == 403
    assert prof.put('/api/fiches-suivi/fiche', json={**_fiche(monde, matiere_id=m.id), 'niveau_cle': 'x',
                                                      'champ': 'lecons_prevues', 'valeur': 3}).status_code == 403
    assert prof.post('/api/fiches-suivi/relancer', json={'trimestre_id': monde.trimestre_id}).status_code == 403
    # Le censeur voit toutes les matières ; il ne désigne pas les animateurs.
    censeur = connecter(monde.censeur_compte)
    assert len(censeur.get(f"/api/fiches-suivi/?trimestre_id={monde.trimestre_id}").get_json()['matieres']) == 2
    assert censeur.put(f"/api/bilan/configuration/animateurs/{autre.id}",
                       json={'matiere_ids': [m.id]}).status_code == 403
    # Réaffectation : l'anglais confié à l'autre enseignant, puis retiré.
    config = admin.put(f"/api/bilan/configuration/animateurs/{autre.id}", json={'matiere_ids': [m.id]}).get_json()
    assert len(config['animateurs']) == 2 and not config['sans_animateur']
    config = admin.delete(f"/api/bilan/configuration/animateurs/{autre.id}").get_json()
    assert [x['id'] for x in config['sans_animateur']] == [m.id]
