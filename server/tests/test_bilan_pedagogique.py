"""Bilan pédagogique trimestriel : évaluations, synthèse (heures dues d'après
l'emploi du temps, progressions, absences), sanctions du conseil, filières,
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


def test_heures_dues_progressions_absences(monde, connecter):
    _peupler(monde)
    # Lundi 21 septembre férié : 3 lundis de cours sur 4.
    db.session.add(JourNonTravaille(annee_scolaire_id=monde.annee_id, date=date(2026, 9, 21), libelle='Férié'))
    db.session.commit()
    prof = connecter(monde.enseignant_compte)
    rep = prof.put(f"/api/progressions/prevus/{monde.mc_id}",
                   json={'annee_scolaire_id': monde.annee_id, 'lecons': 20, 'lecons_digitalisees': 2, 'tp': 4,
                         'tp_digitalises': 0})
    assert rep.status_code == 200, rep.get_json()
    rep = prof.put(f"/api/progressions/sequence/{monde.mc_id}",
                   json={'sequence_id': monde.sequence_id, 'lecons': 8, 'lecons_digitalisees': 1, 'tp': 1,
                         'tp_digitalises': 0})
    assert rep.status_code == 200, rep.get_json()
    liste = prof.get(f"/api/progressions/?annee_scolaire_id={monde.annee_id}&sequence_id={monde.sequence_id}").get_json()
    assert liste['lignes'][0]['saisi'] and liste['lignes'][0]['cumul']['lecons'] == 8
    # Incohérence refusée.
    assert prof.put(f"/api/progressions/sequence/{monde.mc_id}",
                    json={'sequence_id': monde.sequence_id, 'lecons': 1, 'lecons_digitalisees': 3}).status_code == 400

    # Le censeur signale le cours manqué du lundi 14 septembre (2 h).
    censeur = connecter(monde.censeur_compte)
    cours = censeur.get(f"/api/absences-enseignants/cours?annee_scolaire_id={monde.annee_id}"
                        f"&enseignant_id={monde.enseignant_id}&date=2026-09-14").get_json()
    assert len(cours['cours']) == 1 and cours['cours'][0]['heures'] == 2
    rep = censeur.post('/api/absences-enseignants/', json={
        'annee_scolaire_id': monde.annee_id, 'enseignant_id': monde.enseignant_id, 'date': '2026-09-14',
        'cours': [{'matiere_classe_id': monde.mc_id, 'creneau_id': monde.creneau_id}], 'justifiee': False})
    assert rep.status_code == 201 and rep.get_json()['heures'] == 2

    data = censeur.get(_url(monde)).get_json()
    ligne = data['synthese']['blocs'][0]['lignes'][0]
    assert ligne['dues'] == 6 and ligne['programmees'] == 6      # 3 lundis × 2 h (un seul trimestre)
    assert ligne['absences'] == 2 and ligne['faites'] == 4
    assert ligne['presence'] == 66.7
    assert ligne['prevus']['lecons'] == 20 and ligne['faits']['lecons'] == 8 and ligne['taux_lecons'] == 40
    assert ligne['composes'] == 3 and ligne['reussis'] == 2
    assert data['synthese']['total']['taux_reussite'] == 66.67
    assert next(e for e in data['etapes'] if e['cle'] == 'progressions')['etat'] == 'ok'
    cles = [i['cle'] for i in data['analyse']['indicateurs']]
    assert cles == ['heures', 'programmes', 'tp', 'lecons_digitalisees', 'tp_digitalises', 'assiduite']
    assiduite = data['analyse']['indicateurs'][-1]
    assert assiduite['etat'] == 'retard_important' and 'PROF Test' in assiduite['texte']

    # Correction des heures dues, puis retour au calcul.
    assert censeur.put(f"/api/bilan/{monde.trimestre_id}/heures-dues",
                       json={'cle': ligne['cle'], 'valeur': 10, 'motif': 'Rattrapage'}).status_code == 200
    ligne = censeur.get(_url(monde)).get_json()['synthese']['blocs'][0]['lignes'][0]
    assert ligne['dues'] == 10 and ligne['dues_calculees'] == 6 and ligne['correction']['motif'] == 'Rattrapage'
    censeur.put(f"/api/bilan/{monde.trimestre_id}/heures-dues", json={'cle': ligne['cle'], 'valeur': None})
    assert censeur.get(_url(monde)).get_json()['synthese']['blocs'][0]['lignes'][0]['dues'] == 6

    # Texte d'analyse retouché.
    censeur.put(f"/api/bilan/{monde.trimestre_id}/analyse", json={'cle': 'heures', 'texte': 'Bon rythme.'})
    ind = censeur.get(_url(monde)).get_json()['analyse']['indicateurs'][0]
    assert ind['texte'] == 'Bon rythme.' and ind['retouche']


def test_verrou_de_sequence_pour_l_enseignant(monde, connecter):
    s = db.session.get(Sequence, monde.sequence_id)
    s.etat_saisie = 'cloturee'
    db.session.commit()
    prof = connecter(monde.enseignant_compte)
    corps = {'sequence_id': monde.sequence_id, 'lecons': 3}
    assert prof.put(f"/api/progressions/sequence/{monde.mc_id}", json=corps).status_code == 423
    # Le censeur peut encore corriger ; les prévus de l'année restent modifiables.
    censeur = connecter(monde.censeur_compte)
    assert censeur.put(f"/api/progressions/sequence/{monde.mc_id}", json=corps).status_code == 200
    assert prof.put(f"/api/progressions/prevus/{monde.mc_id}",
                    json={'annee_scolaire_id': monde.annee_id, 'lecons': 10}).status_code == 200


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

    # Progression non saisie : l'enseignant est relancé (une fois par jour).
    rep = admin.post(f"/api/bilan/{monde.trimestre_id}/relancer", json={'annee_scolaire_id': monde.annee_id})
    assert rep.get_json()['relances'] == 1
    assert admin.post(f"/api/bilan/{monde.trimestre_id}/relancer",
                      json={'annee_scolaire_id': monde.annee_id}).get_json()['relances'] == 0
    assert Notification.query.filter_by(type='relance_progression').count() == 1


def test_droits(monde, connecter):
    _peupler(monde)
    prof = connecter(monde.enseignant_compte)
    assert prof.get(_url(monde)).status_code == 403
    assert prof.get('/api/absences-enseignants/?annee_scolaire_id=1').status_code == 403
    # L'enseignant ne voit et ne modifie que ses matières-classes.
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
    assert prof.put(f"/api/progressions/prevus/{mc.id}",
                    json={'annee_scolaire_id': monde.annee_id, 'lecons': 5}).status_code == 403
    liste = prof.get(f"/api/progressions/?annee_scolaire_id={monde.annee_id}&sequence_id={monde.sequence_id}").get_json()
    assert [l['matiere_classe_id'] for l in liste['lignes']] == [monde.mc_id]
