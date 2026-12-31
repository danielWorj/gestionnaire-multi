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
from services import fiche_suivi_services as fiches
from services.bilan_services import (
    BilanErreur, construire_bilan, enregistrer_analyse, enregistrer_avis, enregistrer_commentaire, periodes,
    trimestre_scope,
)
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
#     PUT  <trimestre_id>/avis         {intro, raisons[], mesures[]}   (chef d'établissement)
#     POST <trimestre_id>/relancer                    -> notifie les animateurs en retard
#     GET  configuration?annee_scolaire_id=   filières, classes, matières, jours non travaillés
#     GET  configuration/animateurs            animateurs pédagogiques et leurs matières
#     POST/PUT/DELETE configuration/...       (chef d'établissement)
#
#   /api/fiches-suivi/             Animateur pédagogique (Enseignant : ses matières), Censeur, Admin, SuperAdmin
#     GET trimestres?annee_scolaire_id=
#     GET ?trimestre_id=                                  fiches du trimestre (état, par matière)
#     GET fiche?trimestre_id=&matiere_id=&filiere_id=     une fiche (lignes par niveau, totaux)
#     GET fiche/docx?…                                    cette fiche seule en Word
#     GET docx?trimestre_id=                              toutes les fiches en Word (sans le bilan)
#     PUT fiche   {trimestre_id, matiere_id, filiere_id, niveau_cle, champ, valeur|null}
#     PUT fiche/sans-tp {trimestre_id, matiere_id, filiere_id, sans_tp}
#   /api/absences-enseignants/     Censeur, Surveillant, Admin, SuperAdmin
# ---------------------------------------------------------------------------

ADMIN = ("Admin", "SuperAdmin")
ROLES_BILAN = ADMIN + ("Censeur",)
ROLES_FICHES = ADMIN + ("Censeur", "Enseignant")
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


@bilan_bp.route('/<int:trimestre_id>/avis', methods=['PUT'])
def bilan_avis(trimestre_id):
    etablissement = _etablissement()
    enregistrer_avis(etablissement.id, _trimestre(etablissement, trimestre_id), _corps())
    return jsonify({"ok": True}), 200


@bilan_bp.route('/<int:trimestre_id>/relancer', methods=['POST'])
def bilan_relancer(trimestre_id):
    etablissement = _etablissement()
    return jsonify(fiches.relancer(etablissement, _trimestre(etablissement, trimestre_id).id)), 200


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


@bilan_bp.route('/configuration/animateurs', methods=['GET'])
def config_animateurs():
    return jsonify(fiches.animateurs(_etablissement().id)), 200


@bilan_bp.route('/configuration/animateurs/<int:enseignant_id>', methods=['PUT'])
def config_animateur_designer(enseignant_id):
    etablissement = _etablissement()
    fiches.designer(etablissement.id, enseignant_id, _corps().get('matiere_ids'))
    return jsonify(fiches.animateurs(etablissement.id)), 200


@bilan_bp.route('/configuration/animateurs/<int:enseignant_id>', methods=['DELETE'])
def config_animateur_retirer(enseignant_id):
    etablissement = _etablissement()
    fiches.retirer(etablissement.id, enseignant_id)
    return jsonify(fiches.animateurs(etablissement.id)), 200


@bilan_bp.route('/configuration/jours', methods=['POST'])
def config_jour_ajouter():
    return jsonify({"ajoutes": filieres.ajouter_jour(_etablissement().id, _corps())}), 201


@bilan_bp.route('/configuration/jours/<int:jour_id>', methods=['DELETE'])
def config_jour_supprimer(jour_id):
    filieres.supprimer_jour(_etablissement().id, jour_id)
    return jsonify({"ok": True}), 200


# ---------------------------------------------------------------------------
# Fiches de suivi pédagogique
# ---------------------------------------------------------------------------

fiches_suivi_bp = Blueprint('fiches_suivi_api', __name__, url_prefix='/api/fiches-suivi')
_gestionnaire_erreurs(fiches_suivi_bp)


@fiches_suivi_bp.before_request
@jwt_required()
def _require_role_fiches():
    if _role() not in ROLES_FICHES:
        return jsonify({"erreur": "Accès non autorisé"}), 403
    return None


def _matieres_autorisees():
    """Animateur (Enseignant) : les matières qui lui sont confiées ; personnel : toutes (None)."""
    if _role() != "Enseignant":
        return None
    profil = resolve_enseignant_profil(int(get_jwt_identity()))
    if profil is None:
        raise BilanErreur("Aucun profil enseignant n'est relié à ce compte. "
                          "Contactez l'administration de votre établissement.", 404)
    matieres = fiches.matieres_animees(profil.id)
    if not matieres:
        raise BilanErreur("Aucune matière ne vous a été confiée comme animateur pédagogique.", 403)
    return matieres


@fiches_suivi_bp.route('/trimestres', methods=['GET'])
def fiches_trimestres():
    return jsonify(fiches.trimestres(_etablissement().id, request.args.get("annee_scolaire_id", type=int))), 200


@fiches_suivi_bp.route('/', methods=['GET'])
def fiches_liste():
    autorisees = _matieres_autorisees()
    data = fiches.lister(_etablissement(), request.args.get("trimestre_id", type=int), autorisees)
    data["droits"] = {"relancer": _role() in ROLES_BILAN, "personnel": autorisees is None}
    return jsonify(data), 200


@fiches_suivi_bp.route('/docx', methods=['GET'])
def fiches_toutes_docx():
    from services.bilan_docx import generer_fiches
    etablissement = _etablissement()
    annee, trimestre, liste = fiches.document(etablissement, request.args.get("trimestre_id", type=int),
                                              _matieres_autorisees())
    fichier = generer_fiches(etablissement.to_dict(), annee, trimestre, liste)
    nom = f"fiches_suivi_{trimestre['libelle']}_{annee['libelle']}"
    nom = re.sub(r'[^A-Za-z0-9_.-]+', '_', unicodedata.normalize('NFKD', nom).encode('ascii', 'ignore').decode())
    return Response(fichier.getvalue(),
                    mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    headers={"Content-Disposition": f'attachment; filename="{nom}.docx"'})


@fiches_suivi_bp.route('/fiche', methods=['GET'])
def fiches_detail():
    return jsonify(fiches.detail(_etablissement(), request.args, _matieres_autorisees())), 200


@fiches_suivi_bp.route('/fiche/docx', methods=['GET'])
def fiches_docx():
    from services.bilan_docx import generer_annexe
    etablissement = _etablissement()
    fiche = fiches.detail(etablissement, request.args, _matieres_autorisees())
    logo = Path(LOGOS_DIR) / etablissement.logo if etablissement.logo else None
    fichier = generer_annexe(etablissement.to_dict(), fiche, logo)
    nom = f"fiche_suivi_{fiche['matiere']['libelle']}_{(fiche['filiere'] or {}).get('code') or ''}_{fiche['trimestre']['libelle']}"
    nom = re.sub(r'[^A-Za-z0-9_.-]+', '_', unicodedata.normalize('NFKD', nom).encode('ascii', 'ignore').decode())
    return Response(fichier.getvalue(),
                    mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    headers={"Content-Disposition": f'attachment; filename="{nom}.docx"'})


@fiches_suivi_bp.route('/fiche', methods=['PUT'])
def fiches_saisir():
    return jsonify(fiches.enregistrer(_etablissement(), _corps(), _auteur(), _matieres_autorisees())), 200


@fiches_suivi_bp.route('/fiche/sans-tp', methods=['PUT'])
def fiches_sans_tp():
    return jsonify(fiches.enregistrer_sans_tp(_etablissement(), _corps(), _auteur(), _matieres_autorisees())), 200


@fiches_suivi_bp.route('/relancer', methods=['POST'])
def fiches_relancer():
    if _role() not in ROLES_BILAN:
        return jsonify({"erreur": "Accès non autorisé"}), 403
    return jsonify(fiches.relancer(_etablissement(), _corps().get('trimestre_id'))), 200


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
    return jsonify(absences.enseignants(_etablissement().id)), 200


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
