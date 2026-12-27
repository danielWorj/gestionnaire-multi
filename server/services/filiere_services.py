"""Configuration du bilan pédagogique : filières (et classes rattachées),
type des matières (générale / professionnelle), jours non travaillés."""
import re
from datetime import date, timedelta

from extensions import db
from models.bilan_models import JourNonTravaille, TYPES_ENSEIGNEMENT
from models.pedagogie_models import Matiere
from models.structure_models import AnneeScolaire, Classe, Filiere, Trimestre, cle_trimestre
from services.bulletin_services import classe_label, classe_nom_court
from services.bilan_services import BilanErreur


def _cle(texte):
    """'E.S.F 1' -> 'esf1' ; sert à rapprocher une classe du code de sa filière."""
    return re.sub(r'[^a-z0-9]', '', (texte or '').lower())


def classe_de_filiere(classe, code):
    """Vrai si le nom de la classe (ou son option) commence par le code de la
    filière, suivi seulement d'un numéro : « MACO 2 », « E.S.F 1 » -> MACO, ESF."""
    code = _cle(code)
    if not code:
        return False
    for source in (classe.option, classe_label(classe)):
        jetons = re.split(r'\s+', (source or '').strip())
        if jetons and _cle(jetons[0]) == code:
            return True
        cle = _cle(source)
        if cle.startswith(code) and cle[len(code):].isdigit():
            return True
    return False


def configuration(etablissement_id, annee_id=None):
    filieres = Filiere.query.filter_by(etablissement_id=etablissement_id).order_by(Filiere.ordre, Filiere.code).all()
    classes = sorted(Classe.query.filter_by(etablissement_id=etablissement_id).all(), key=lambda c: classe_label(c).lower())
    matieres = Matiere.query.filter_by(etablissement_id=etablissement_id).order_by(Matiere.libelle).all()
    out = {
        "filieres": [f.to_dict() for f in filieres],
        "classes": [{"id": c.id, "label": classe_nom_court(c), "filiere_id": c.filiere_id} for c in classes],
        "matieres": [{"id": m.id, "libelle": m.libelle, "type_enseignement": m.type_enseignement or 'general'}
                     for m in matieres],
        "jours_non_travailles": [], "trimestres": [],
    }
    annee = AnneeScolaire.query.filter_by(id=annee_id, etablissement_id=etablissement_id).first() if annee_id else None
    if annee:
        out["jours_non_travailles"] = [j.to_dict() for j in JourNonTravaille.query.filter_by(annee_scolaire_id=annee.id)
                                       .order_by(JourNonTravaille.date).all()]
        out["trimestres"] = [t.to_dict() for t in sorted(Trimestre.query.filter_by(annee_scolaire_id=annee.id).all(),
                                                         key=cle_trimestre)]
    return out


def _valider(data, etablissement_id, exclure_id=None):
    code = (data.get('code') or '').strip().upper()
    if not code or len(code) > 20:
        raise BilanErreur("Code de filière requis (20 caractères au plus)")
    doublon = Filiere.query.filter(Filiere.etablissement_id == etablissement_id, db.func.upper(Filiere.code) == code)
    if exclure_id:
        doublon = doublon.filter(Filiere.id != exclure_id)
    if doublon.first():
        raise BilanErreur(f"La filière {code} existe déjà")
    libelle = (data.get('libelle') or '').strip()[:150] or None
    regroupement = (data.get('regroupement') or '').strip().upper()[:50] or None
    return code, libelle, regroupement


def creer_filiere(etablissement_id, data):
    code, libelle, regroupement = _valider(data, etablissement_id)
    ordre = (db.session.query(db.func.max(Filiere.ordre)).filter_by(etablissement_id=etablissement_id).scalar() or 0) + 1
    f = Filiere(etablissement_id=etablissement_id, code=code, libelle=libelle, regroupement=regroupement, ordre=ordre)
    db.session.add(f)
    db.session.flush()
    # Rattachement proposé : les classes sans filière dont le nom commence par le code.
    rattachees = 0
    for c in Classe.query.filter_by(etablissement_id=etablissement_id, filiere_id=None).all():
        if classe_de_filiere(c, code):
            c.filiere_id = f.id
            rattachees += 1
    db.session.commit()
    return {**f.to_dict(), "classes_rattachees": rattachees}


def _filiere(etablissement_id, filiere_id):
    f = Filiere.query.filter_by(id=filiere_id, etablissement_id=etablissement_id).first()
    if not f:
        raise BilanErreur("Filière introuvable", 404)
    return f


def modifier_filiere(etablissement_id, filiere_id, data):
    f = _filiere(etablissement_id, filiere_id)
    f.code, f.libelle, f.regroupement = _valider({**f.to_dict(), **data}, etablissement_id, exclure_id=f.id)
    if 'ordre' in data:
        try:
            f.ordre = int(data['ordre'])
        except (TypeError, ValueError):
            raise BilanErreur("Ordre invalide")
    db.session.commit()
    return f.to_dict()


def supprimer_filiere(etablissement_id, filiere_id):
    f = _filiere(etablissement_id, filiere_id)
    for c in Classe.query.filter_by(filiere_id=f.id).all():
        c.filiere_id = None
    db.session.delete(f)
    db.session.commit()


def affecter_classe(etablissement_id, classe_id, filiere_id):
    c = Classe.query.filter_by(id=classe_id, etablissement_id=etablissement_id).first()
    if not c:
        raise BilanErreur("Classe introuvable", 404)
    c.filiere_id = _filiere(etablissement_id, filiere_id).id if filiere_id else None
    db.session.commit()


def type_matiere(etablissement_id, matiere_id, valeur):
    m = Matiere.query.filter_by(id=matiere_id, etablissement_id=etablissement_id).first()
    if not m:
        raise BilanErreur("Matière introuvable", 404)
    if valeur not in TYPES_ENSEIGNEMENT:
        raise BilanErreur("Type invalide (general ou professionnel)")
    m.type_enseignement = valeur
    db.session.commit()


def ajouter_jour(etablissement_id, data):
    annee = AnneeScolaire.query.filter_by(id=data.get('annee_scolaire_id'), etablissement_id=etablissement_id).first()
    if not annee:
        raise BilanErreur("Année scolaire introuvable", 404)
    try:
        debut = date.fromisoformat(data.get('date'))
        fin = date.fromisoformat(data.get('date_fin')) if data.get('date_fin') else debut
    except (TypeError, ValueError):
        raise BilanErreur("Date invalide")
    if fin < debut or (fin - debut).days > 60:
        raise BilanErreur("Période invalide (60 jours au plus)")
    libelle = (data.get('libelle') or '').strip()[:100] or None
    existants = {j.date for j in JourNonTravaille.query.filter_by(annee_scolaire_id=annee.id).all()}
    n = 0
    d = debut
    while d <= fin:
        if d not in existants and d.weekday() < 6:
            db.session.add(JourNonTravaille(annee_scolaire_id=annee.id, date=d, libelle=libelle))
            n += 1
        d += timedelta(days=1)
    db.session.commit()
    return n


def supprimer_jour(etablissement_id, jour_id):
    j = (JourNonTravaille.query.join(AnneeScolaire, AnneeScolaire.id == JourNonTravaille.annee_scolaire_id)
         .filter(JourNonTravaille.id == jour_id, AnneeScolaire.etablissement_id == etablissement_id).first())
    if not j:
        raise BilanErreur("Jour introuvable", 404)
    db.session.delete(j)
    db.session.commit()
