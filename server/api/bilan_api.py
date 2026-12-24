import re
import unicodedata
from pathlib import Path

from flask import Blueprint, Response, jsonify, request
from flask_jwt_extended import get_jwt, get_jwt_identity, jwt_required

from extensions import db
from models.authentification_models import SuperAdmin, Utilisateur
from models.structure_models import Etablissement
from services import absence_enseignant_services as absences
from services import filiere_services as filieres
from services import progression_services as progressions
from services.bilan_services import (
    BilanErreur, construire_bilan, enregistrer_analyse, enregistrer_avis, enregistrer_commentaire,
    enregistrer_heures_dues, periodes, trimestre_scope,
)
from services.evaluation_services import resolve_enseignant_matiere_classe_ids
from services.pedagogie_services import resolve_enseignant_profil
from services.structure_services import LOGOS_DIR

# ---------------------------------------------------------------------------
# Bilan pédagogique trimestriel (cf. services/bilan_services.py)
#
#   /api/bilan/                    Admin, SuperAdmin (chef d'établissement), Censeur
#     GET  periodes?annee_scolaire_id=                -> trimestres
#     GET  ?annee_scolaire_id=&trimestre_id=          -> bilan complet (JSON)
#     GET  docx?annee_scolaire_id=&trimestre_id=      -> document Word
#     PUT  <trimestre_id>/commentaire  {style, formule, texte|null}
#     PUT  <trimestre_id>/analyse      {cle, texte|null}
#     PUT  <trimestre_id>/heures-dues  {cle, valeur|null, motif}
#     PUT  <trimestre_id>/avis         {intro, raisons[], mesures[]}   (chef d'établissement)
#     POST <trimestre_id>/relancer     {annee_scolaire_id}  -> notifie les enseignants en retard
#     GET  configuration?annee_scolaire_id=   filières, classes, matières, jours non travaillés
#     POST/PUT/DELETE configuration/...       (chef d'établissement)
#
#   /api/progressions/             Enseignant (ses matières-classes), Surveillant, Censeur, Admin, SuperAdmin
#   /api/absences-enseignants/     Censeur, Surveillant, Admin, SuperAdmin
# ---------------------------------------------------------------------------

ADMIN = ("Admin", "SuperAdmin")
ROLES_BILAN = ADMIN + ("Censeur",)
ROLES_PROGRESSION = ADMIN + ("Censeur", "Surveillant", "Enseignant")
ROLES_ABSENCES = ADMIN + ("Censeur", "Surveillant")


def _role():
    return get_jwt().get("role")


def _etablissement():
    claims = get_jwt()
    etab_id = request.args.get("etablissement_id", type=int) if claims.get("role") == "SuperAdmin" \
        else claims.get("etablissement_id")
    etablissement = db.session.get(Etablissement, etab_id) if etab_id else None
    if etablissement is None:
        raise BilanErreur("etablissement_id requis")
    return etablissement


def _auteur():
    role = _role()
    ident = int(get_jwt_identity())
    compte = db.session.get(SuperAdmin if role == "SuperAdmin" else Utilisateur, ident)
    nom = compte.nom if compte else ''
    libelle = {"Admin": "Chef d'établissement"}.get(role, role)
    return f"{nom} ({libelle})" if nom else libelle


def _corps():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BilanErreur("Données JSON attendues")
    return data


def _trimestre(etablissement, trimestre_id):
    t = trimestre_scope(etablissement.id, trimestre_id)
    if not t:
        raise BilanErreur("Trimestre introuvable", 404)
    return t


def _gestionnaire_erreurs(bp):
    @bp.errorhandler(BilanErreur)
    def _erreur(err):
        return jsonify({"erreur": err.message}), err.status


# ---------------------------------------------------------------------------
# Bilan
# ---------------------------------------------------------------------------

bilan_bp = Blueprint('bilan_api', __name__, url_prefix='/api/bilan')
_gestionnaire_erreurs(bilan_bp)


@bilan_bp.before_request
@jwt_required()
def _require_role_bilan():
    if _role() not in ROLES_BILAN:
        return jsonify({"erreur": "Accès non autorisé"}), 403
    # Configuration et avis : chef d'établissement seulement.
    ecriture = request.method in ('POST', 'PUT', 'DELETE')
    if ecriture and (request.path.endswith('/avis') or '/configuration' in request.path) and _role() not in ADMIN:
        return jsonify({"erreur": "Réservé au chef d'établissement"}), 403
    return None


@bilan_bp.route('/periodes', methods=['GET'])
def bilan_periodes():
    return jsonify(periodes(_etablissement(), request.args.get("annee_scolaire_id", type=int))), 200


@bilan_bp.route('/', methods=['GET'])
def bilan_donnees():
    data = construire_bilan(_etablissement(), request.args.get("annee_scolaire_id", type=int),
                            request.args.get("trimestre_id", type=int))
    data["droits"] = {"avis": _role() in ADMIN, "configuration": _role() in ADMIN}
    return jsonify(data), 200


@bilan_bp.route('/docx', methods=['GET'])
def bilan_docx():
    from services.bilan_docx import generer_docx
    etablissement = _etablissement()
    data = construire_bilan(etablissement, request.args.get("annee_scolaire_id", type=int),
                            request.args.get("trimestre_id", type=int))
    data["etablissement"]["bp_numero"] = re.sub(r'^\s*(B\.?\s*P\.?|P\.?\s*O\.?\s*Box)\s*', '',
                                                data["etablissement"].get("bp") or '', flags=re.I)
    logo = Path(LOGOS_DIR) / etablissement.logo if etablissement.logo else None
    fichier = generer_docx(data, logo)
    nom = f"bilan_pedagogique_{data['trimestre']['libelle']}_{data['annee']['libelle']}"
    nom = re.sub(r'[^A-Za-z0-9_.-]+', '_', unicodedata.normalize('NFKD', nom).encode('ascii', 'ignore').decode())
    return Response(fichier.getvalue(),
                    mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    headers={"Content-Disposition": f'attachment; filename="{nom}.docx"'})


@bilan_bp.route('/<int:trimestre_id>/commentaire', methods=['PUT'])
def bilan_commentaire(trimestre_id):
    etablissement = _etablissement()
    enregistrer_commentaire(etablissement.id, _trimestre(etablissement, trimestre_id), _corps())
    return jsonify({"ok": True}), 200


@bilan_bp.route('/<int:trimestre_id>/analyse', methods=['PUT'])
def bilan_analyse(trimestre_id):
    etablissement = _etablissement()
    enregistrer_analyse(etablissement.id, _trimestre(etablissement, trimestre_id), _corps())
    return jsonify({"ok": True}), 200


@bilan_bp.route('/<int:trimestre_id>/heures-dues', methods=['PUT'])
def bilan_heures_dues(trimestre_id):
    etablissement = _etablissement()
    enregistrer_heures_dues(etablissement.id, _trimestre(etablissement, trimestre_id), _corps(), _auteur())
    return jsonify({"ok": True}), 200


@bilan_bp.route('/<int:trimestre_id>/avis', methods=['PUT'])
def bilan_avis(trimestre_id):
    etablissement = _etablissement()
    enregistrer_avis(etablissement.id, _trimestre(etablissement, trimestre_id), _corps())
    return jsonify({"ok": True}), 200


@bilan_bp.route('/<int:trimestre_id>/relancer', methods=['POST'])
def bilan_relancer(trimestre_id):
    etablissement = _etablissement()
    return jsonify(progressions.relancer(etablissement, _corps().get('annee_scolaire_id'), trimestre_id)), 200


# --- Configuration -----------------------------------------------------------

@bilan_bp.route('/configuration', methods=['GET'])
def config_lire():
    return jsonify(filieres.configuration(_etablissement().id, request.args.get("annee_scolaire_id", type=int))), 200


@bilan_bp.route('/configuration/filieres', methods=['POST'])
def config_filiere_creer():
    return jsonify(filieres.creer_filiere(_etablissement().id, _corps())), 201


@bilan_bp.route('/configuration/filieres/<int:filiere_id>', methods=['PUT'])
def config_filiere_modifier(filiere_id):
    return jsonify(filieres.modifier_filiere(_etablissement().id, filiere_id, _corps())), 200


@bilan_bp.route('/configuration/filieres/<int:filiere_id>', methods=['DELETE'])
def config_filiere_supprimer(filiere_id):
    filieres.supprimer_filiere(_etablissement().id, filiere_id)
    return jsonify({"ok": True}), 200


@bilan_bp.route('/configuration/classes/<int:classe_id>', methods=['PUT'])
def config_classe(classe_id):
    filieres.affecter_classe(_etablissement().id, classe_id, _corps().get('filiere_id'))
    return jsonify({"ok": True}), 200


@bilan_bp.route('/configuration/matieres/<int:matiere_id>', methods=['PUT'])
def config_matiere(matiere_id):
    filieres.type_matiere(_etablissement().id, matiere_id, _corps().get('type_enseignement'))
    return jsonify({"ok": True}), 200


@bilan_bp.route('/configuration/jours', methods=['POST'])
def config_jour_ajouter():
    return jsonify({"ajoutes": filieres.ajouter_jour(_etablissement().id, _corps())}), 201


@bilan_bp.route('/configuration/jours/<int:jour_id>', methods=['DELETE'])
def config_jour_supprimer(jour_id):
    filieres.supprimer_jour(_etablissement().id, jour_id)
    return jsonify({"ok": True}), 200


# ---------------------------------------------------------------------------
# Progressions (leçons et TP)
# ---------------------------------------------------------------------------

progression_bp = Blueprint('progression_api', __name__, url_prefix='/api/progressions')
_gestionnaire_erreurs(progression_bp)


@progression_bp.before_request
@jwt_required()
def _require_role_progression():
    if _role() not in ROLES_PROGRESSION:
        return jsonify({"erreur": "Accès non autorisé"}), 403
    return None


def _mc_autorises():
    """Enseignant : ses matières-classes ; personnel : toutes (None)."""
    if _role() != "Enseignant":
        return None
    profil = resolve_enseignant_profil(int(get_jwt_identity()))
    if profil is None:
        raise BilanErreur("Aucun profil enseignant n'est relié à ce compte. "
                          "Contactez l'administration de votre établissement.", 404)
    return resolve_enseignant_matiere_classe_ids(profil.id) or set()


@progression_bp.route('/sequences', methods=['GET'])
def progression_sequences():
    return jsonify(progressions.sequences(_etablissement().id, request.args.get("annee_scolaire_id", type=int))), 200


@progression_bp.route('/enseignants', methods=['GET'])
def progression_enseignants():
    if _role() == "Enseignant":
        return jsonify([]), 200
    return jsonify(progressions.enseignants(_etablissement().id)), 200


@progression_bp.route('/', methods=['GET'])
def progression_liste():
    data = progressions.lister(_etablissement().id, request.args.get("annee_scolaire_id", type=int),
                               request.args.get("sequence_id", type=int), _mc_autorises(),
                               request.args.get("enseignant_id", type=int))
    data["peut_corriger_verrou"] = _role() != "Enseignant"
    return jsonify(data), 200


@progression_bp.route('/prevus/<int:mc_id>', methods=['PUT'])
def progression_prevus(mc_id):
    return jsonify(progressions.enregistrer_prevus(_etablissement().id, mc_id, _corps(), _mc_autorises())), 200


@progression_bp.route('/sequence/<int:mc_id>', methods=['PUT'])
def progression_sequence(mc_id):
    return jsonify(progressions.enregistrer_sequence(_etablissement().id, mc_id, _corps(), _mc_autorises(),
                                                     respecter_verrou=_role() == "Enseignant")), 200


# ---------------------------------------------------------------------------
# Absences des enseignants
# ---------------------------------------------------------------------------

absence_enseignant_bp = Blueprint('absence_enseignant_api', __name__, url_prefix='/api/absences-enseignants')
_gestionnaire_erreurs(absence_enseignant_bp)


@absence_enseignant_bp.before_request
@jwt_required()
def _require_role_absences():
    if _role() not in ROLES_ABSENCES:
        return jsonify({"erreur": "Accès non autorisé"}), 403
    return None


@absence_enseignant_bp.route('/', methods=['GET'])
def absences_liste():
    return jsonify(absences.recapitulatif(_etablissement().id, request.args.get("annee_scolaire_id", type=int),
                                          request.args.get("trimestre_id", type=int))), 200


@absence_enseignant_bp.route('/enseignants', methods=['GET'])
def absences_enseignants():
    return jsonify(progressions.enseignants(_etablissement().id)), 200


@absence_enseignant_bp.route('/cours', methods=['GET'])
def absences_cours():
    return jsonify(absences.cours_du_jour(_etablissement().id, request.args.get("annee_scolaire_id", type=int),
                                         request.args.get("enseignant_id", type=int),
                                         request.args.get("date"))), 200


@absence_enseignant_bp.route('/', methods=['POST'])
def absences_signaler():
    return jsonify(absences.signaler(_etablissement().id, _corps(), _auteur())), 201


@absence_enseignant_bp.route('/<int:absence_id>', methods=['PUT'])
def absences_modifier(absence_id):
    absences.modifier(_etablissement().id, absence_id, _corps())
    return jsonify({"ok": True}), 200


@absence_enseignant_bp.route('/<int:absence_id>', methods=['DELETE'])
def absences_supprimer(absence_id):
    absences.supprimer(_etablissement().id, absence_id)
    return jsonify({"ok": True}), 200
