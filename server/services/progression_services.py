"""Progressions des enseignants (leçons et TP) pour le bilan pédagogique.

  - prévus de l'année : saisis une fois par matière-classe, par l'enseignant
    ou par le surveillant, le censeur, le chef d'établissement ;
  - réalisé par séquence : leçons et TP faits pendant la séquence (dont
    digitalisés). Comme les notes, la saisie de l'enseignant est verrouillée
    après la clôture de la séquence ; le personnel peut encore corriger.
"""
from datetime import date

from extensions import db
from models.bilan_models import ProgressionPrevue, ProgressionSequence
from models.notification_models import Notification
from models.pedagogie_models import Enseignant, MatiereClasse
from models.structure_models import AnneeScolaire, Classe, Sequence, Trimestre, sequences_de_annee
from services.bulletin_services import classe_nom_court
from services.bilan_services import CHAMPS_PROGRESSION, BilanErreur, progressions_manquantes, trimestre_scope

MAXI = 1000


def _valeurs(data):
    out = {}
    for k in CHAMPS_PROGRESSION:
        v = data.get(k, 0)
        if v in (None, ''):
            v = 0
        try:
            v = int(v)
        except (TypeError, ValueError):
            raise BilanErreur("Les nombres de leçons et de TP doivent être des entiers")
        if v < 0 or v > MAXI:
            raise BilanErreur(f"Valeur hors limites (0 à {MAXI})")
        out[k] = v
    if out['lecons_digitalisees'] > out['lecons']:
        raise BilanErreur("Les leçons digitalisées ne peuvent pas dépasser le nombre de leçons")
    if out['tp_digitalises'] > out['tp']:
        raise BilanErreur("Les TP digitalisés ne peuvent pas dépasser le nombre de TP")
    return out


def _mc_scope(etablissement_id, mc_id, mc_ids_autorises=None):
    mc = (MatiereClasse.query.join(Classe, Classe.id == MatiereClasse.classe_id)
          .filter(MatiereClasse.id == mc_id, Classe.etablissement_id == etablissement_id).first())
    if not mc:
        raise BilanErreur("Matière-classe introuvable", 404)
    if mc_ids_autorises is not None and mc.id not in mc_ids_autorises:
        raise BilanErreur("Cette classe ne fait pas partie de vos enseignements", 403)
    return mc


def _annee(etablissement_id, annee_id):
    annee = AnneeScolaire.query.filter_by(id=annee_id, etablissement_id=etablissement_id).first() if annee_id else None
    if not annee:
        raise BilanErreur("Année scolaire introuvable", 404)
    return annee


def lister(etablissement_id, annee_id, sequence_id, mc_ids_autorises=None, enseignant_id=None):
    """Lignes de progression (une par matière-classe) pour une séquence."""
    annee = _annee(etablissement_id, annee_id)
    sequences = sequences_de_annee(annee.id)
    sequence = next((s for s in sequences if s.id == sequence_id), None)
    if sequence is None:
        raise BilanErreur("Séquence introuvable pour cette année scolaire", 404)
    precedentes = [s.id for s in sequences[:sequences.index(sequence) + 1]]

    q = MatiereClasse.query.join(Classe, Classe.id == MatiereClasse.classe_id).filter(
        Classe.etablissement_id == etablissement_id)
    if mc_ids_autorises is not None:
        q = q.filter(MatiereClasse.id.in_(mc_ids_autorises or {0}))
    if enseignant_id:
        q = q.filter(MatiereClasse.enseignant_id == enseignant_id)
    liens = q.all()
    mc_ids = [mc.id for mc in liens]
    prevus = {p.matiere_classe_id: p for p in ProgressionPrevue.query.filter(
        ProgressionPrevue.annee_scolaire_id == annee.id, ProgressionPrevue.matiere_classe_id.in_(mc_ids or [0])).all()}
    cumuls, courantes = {}, {}
    for p in ProgressionSequence.query.filter(ProgressionSequence.matiere_classe_id.in_(mc_ids or [0]),
                                              ProgressionSequence.sequence_id.in_(precedentes)).all():
        c = cumuls.setdefault(p.matiere_classe_id, dict.fromkeys(CHAMPS_PROGRESSION, 0))
        for k in CHAMPS_PROGRESSION:
            c[k] += getattr(p, k) or 0
        if p.sequence_id == sequence.id:
            courantes[p.matiere_classe_id] = p.valeurs()

    lignes = []
    for mc in liens:
        p = prevus.get(mc.id)
        lignes.append({
            "matiere_classe_id": mc.id,
            "classe_id": mc.classe_id,
            "classe": classe_nom_court(mc.classe) if mc.classe else '—',
            "matiere_id": mc.matiere_id,
            "matiere": mc.matiere.libelle if mc.matiere else '—',
            "enseignant_id": mc.enseignant_id,
            "enseignant": f"{(mc.enseignant.nom or '').upper()} {(mc.enseignant.prenom or '').title()}".strip()
                          if mc.enseignant else '—',
            "prevus": p.valeurs() if p else None,
            "sequence": courantes.get(mc.id),
            "cumul": cumuls.get(mc.id, dict.fromkeys(CHAMPS_PROGRESSION, 0)),
            "saisi": mc.id in courantes,
        })
    lignes.sort(key=lambda l: (l["classe"].lower(), l["matiere"].lower()))
    return {
        "sequence": {"id": sequence.id, "libelle": sequence.libelle, "verrouillee": sequence.est_verrouillee(),
                     "trimestre": sequence.trimestre.libelle if sequence.trimestre else None,
                     "date_fin": sequence.date_fin.isoformat() if sequence.date_fin else None},
        "lignes": lignes,
    }


def sequences(etablissement_id, annee_id):
    annee = _annee(etablissement_id, annee_id)
    return [{"id": s.id, "libelle": s.libelle, "trimestre": s.trimestre.libelle if s.trimestre else None,
             "verrouillee": s.est_verrouillee(),
             "date_debut": s.date_debut.isoformat() if s.date_debut else None,
             "date_fin": s.date_fin.isoformat() if s.date_fin else None} for s in sequences_de_annee(annee.id)]


def enregistrer_prevus(etablissement_id, mc_id, data, mc_ids_autorises=None):
    mc = _mc_scope(etablissement_id, mc_id, mc_ids_autorises)
    annee = _annee(etablissement_id, data.get('annee_scolaire_id'))
    valeurs = _valeurs(data)
    p = ProgressionPrevue.query.filter_by(matiere_classe_id=mc.id, annee_scolaire_id=annee.id).first()
    if p is None:
        p = ProgressionPrevue(matiere_classe_id=mc.id, annee_scolaire_id=annee.id)
        db.session.add(p)
    for k, v in valeurs.items():
        setattr(p, k, v)
    db.session.commit()
    return p.valeurs()


def enregistrer_sequence(etablissement_id, mc_id, data, mc_ids_autorises=None, respecter_verrou=True):
    mc = _mc_scope(etablissement_id, mc_id, mc_ids_autorises)
    sequence = (Sequence.query.join(Trimestre, Trimestre.id == Sequence.trimestre_id)
                .join(AnneeScolaire, AnneeScolaire.id == Trimestre.annee_scolaire_id)
                .filter(Sequence.id == data.get('sequence_id'),
                        AnneeScolaire.etablissement_id == etablissement_id).first())
    if not sequence:
        raise BilanErreur("Séquence introuvable", 404)
    if respecter_verrou and sequence.est_verrouillee():
        raise BilanErreur("Cette séquence est clôturée : demandez au censeur de corriger votre progression.", 423)
    valeurs = _valeurs(data)
    p = ProgressionSequence.query.filter_by(matiere_classe_id=mc.id, sequence_id=sequence.id).first()
    if p is None:
        p = ProgressionSequence(matiere_classe_id=mc.id, sequence_id=sequence.id)
        db.session.add(p)
    for k, v in valeurs.items():
        setattr(p, k, v)
    db.session.commit()
    return p.valeurs()


def enseignants(etablissement_id):
    return [{"id": e.id, "nom": f"{(e.nom or '').upper()} {(e.prenom or '').title()}".strip()}
            for e in Enseignant.query.filter_by(etablissement_id=etablissement_id)
            .order_by(Enseignant.nom, Enseignant.prenom).all()]


def relancer(etablissement, annee_id, trimestre_id):
    """Notifie les enseignants dont la progression du trimestre est incomplète
    (une relance par jour au plus). -> nombre d'enseignants relancés."""
    trimestre = trimestre_scope(etablissement.id, trimestre_id)
    if not trimestre or trimestre.annee_scolaire_id != annee_id:
        raise BilanErreur("Trimestre introuvable", 404)
    annee = _annee(etablissement.id, annee_id)
    _, manquants = progressions_manquantes(etablissement.id, annee, trimestre)
    cle = f"progression|{trimestre.id}|{date.today().isoformat()}"
    deja = {u for (u,) in db.session.query(Notification.utilisateur_id).filter(
        Notification.etablissement_id == etablissement.id, Notification.cle == cle, Notification.role == 'Enseignant').all()}
    n = 0
    for m in manquants:
        if not m["utilisateur_id"] or m["utilisateur_id"] in deja:
            continue
        db.session.add(Notification(
            etablissement_id=etablissement.id, utilisateur_id=m["utilisateur_id"], role='Enseignant',
            type='relance_progression', niveau='alerte', lien='/enseignant/progression', cle=cle,
            titre=f"Progression du {trimestre.libelle} à compléter",
            message=f"Le bilan pédagogique du {trimestre.libelle} est en préparation. Merci de saisir vos leçons et TP "
                    f"({m['manquantes']} classe{'s' if m['manquantes'] > 1 else ''} à compléter)."))
        n += 1
    db.session.commit()
    return {"relances": n, "sans_compte": sum(1 for m in manquants if not m["utilisateur_id"])}
