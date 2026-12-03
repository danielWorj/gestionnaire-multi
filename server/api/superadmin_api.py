from flask import Blueprint, current_app, jsonify, request, send_file
from flask_jwt_extended import get_jwt, get_jwt_identity, jwt_required

from services.superadmin_services import (
    creer_superadmin, lister_superadmins, modifier_superadmin, reinitialiser_mdp_superadmin, vue_reseau,
)
from services.sauvegarde_services import (
    demander_restauration, demander_sauvegarde, fichier_sauvegarde, fichier_sauvegarde_etablissement,
    lister_sauvegardes,
)

# ---------------------------------------------------------------------------
# Supervision de la plateforme — SuperAdmin uniquement.
#
# GET  /api/superadmin/vue-reseau                     indicateurs de tous les établissements
# GET  /api/superadmin/comptes                        comptes SuperAdmin
# POST /api/superadmin/comptes                        {nom, email} -> mot de passe généré (affiché une fois)
# PUT  /api/superadmin/comptes/<id>                   {nom?, email?, actif?}
# POST /api/superadmin/comptes/<id>/reinitialiser     nouveau mot de passe généré
# GET  /api/superadmin/sauvegardes                    état + liste des sauvegardes
# POST /api/superadmin/sauvegardes                    « Sauvegarder maintenant »
# GET  /api/superadmin/sauvegardes/<id>/<base|fichiers>  téléchargement
# GET  /api/superadmin/sauvegardes/<id>/etablissements/<eid>/<base|fichiers>
#                                                     téléchargement d'UN établissement
# POST /api/superadmin/sauvegardes/<id>/etablissements/<eid>/restaurer
#                                                     {confirmation: nom, fichiers: bool}
#
# Les sauvegardes, globales comme par établissement, sont réservées au
# SuperAdmin (jamais à l'Admin d'un établissement).
#
# Garde-fous : on ne se désactive pas soi-même, il reste toujours au moins
# un SuperAdmin actif, et la réinitialisation ne vise que les AUTRES comptes
# (pour soi : /api/auth/superadmin/change-password, qui exige l'ancien).
# ---------------------------------------------------------------------------

superadmin_supervision_bp = Blueprint('superadmin_supervision', __name__, url_prefix='/api/superadmin')


@superadmin_supervision_bp.before_request
@jwt_required()
def _require_superadmin():
    claims = get_jwt()
    if claims.get('type_compte') != 'superadmin' or claims.get('role') != 'SuperAdmin':
        return jsonify({"erreur": "Accès réservé au SuperAdmin"}), 403
    return None


def _courant_id():
    return int(get_jwt_identity())


@superadmin_supervision_bp.route('/vue-reseau', methods=['GET'])
def vue_reseau_endpoint():
    return jsonify(vue_reseau()), 200


@superadmin_supervision_bp.route('/comptes', methods=['GET'])
def comptes_liste():
    return jsonify(lister_superadmins()), 200


@superadmin_supervision_bp.route('/comptes', methods=['POST'])
def comptes_creer():
    result, status = creer_superadmin(request.get_json(silent=True) or {})
    return jsonify(result), status


@superadmin_supervision_bp.route('/comptes/<int:compte_id>', methods=['PUT'])
def comptes_modifier(compte_id):
    result, status = modifier_superadmin(compte_id, request.get_json(silent=True) or {}, _courant_id())
    return jsonify(result), status


@superadmin_supervision_bp.route('/comptes/<int:compte_id>/reinitialiser', methods=['POST'])
def comptes_reinitialiser(compte_id):
    result, status = reinitialiser_mdp_superadmin(compte_id, _courant_id())
    return jsonify(result), status


@superadmin_supervision_bp.route('/sauvegardes', methods=['GET'])
def sauvegardes_liste():
    return jsonify(lister_sauvegardes()), 200


@superadmin_supervision_bp.route('/sauvegardes', methods=['POST'])
def sauvegardes_demander():
    auteur = f"SuperAdmin #{_courant_id()}"
    current_app.logger.info('Sauvegarde manuelle demandée par %s', auteur)
    result, status = demander_sauvegarde(auteur)
    return jsonify(result), status


@superadmin_supervision_bp.route('/sauvegardes/<sauvegarde_id>/<quoi>', methods=['GET'])
def sauvegardes_telecharger(sauvegarde_id, quoi):
    trouve = fichier_sauvegarde(sauvegarde_id, quoi)
    if not trouve:
        return jsonify({"erreur": "Sauvegarde introuvable"}), 404
    chemin, nom, mimetype = trouve
    # Trace d'exploitation : une sauvegarde contient toutes les données de la plateforme.
    current_app.logger.warning('Téléchargement de sauvegarde %s/%s par SuperAdmin #%s depuis %s',
                               sauvegarde_id, quoi, _courant_id(), request.remote_addr)
    return _envoyer(chemin, nom, mimetype)


def _envoyer(chemin, nom, mimetype):
    reponse = send_file(chemin, mimetype=mimetype, as_attachment=True, download_name=nom,
                        conditional=True, max_age=0)
    reponse.headers['Cache-Control'] = 'no-store'
    return reponse


@superadmin_supervision_bp.route('/sauvegardes/<sauvegarde_id>/etablissements/<int:etablissement_id>/<quoi>',
                                 methods=['GET'])
def sauvegardes_etablissement_telecharger(sauvegarde_id, etablissement_id, quoi):
    trouve = fichier_sauvegarde_etablissement(sauvegarde_id, etablissement_id, quoi)
    if not trouve:
        return jsonify({"erreur": "Sauvegarde introuvable"}), 404
    chemin, nom, mimetype = trouve
    current_app.logger.warning('Téléchargement de sauvegarde %s/établissement %s/%s par SuperAdmin #%s depuis %s',
                               sauvegarde_id, etablissement_id, quoi, _courant_id(), request.remote_addr)
    return _envoyer(chemin, nom, mimetype)


@superadmin_supervision_bp.route('/sauvegardes/<sauvegarde_id>/etablissements/<int:etablissement_id>/restaurer',
                                 methods=['POST'])
def sauvegardes_etablissement_restaurer(sauvegarde_id, etablissement_id):
    result, status = demander_restauration(sauvegarde_id, etablissement_id,
                                           request.get_json(silent=True), _courant_id())
    if status == 202:
        current_app.logger.warning("Restauration de l'établissement %s depuis %s demandée par SuperAdmin #%s depuis %s",
                                   etablissement_id, sauvegarde_id, _courant_id(), request.remote_addr)
    return jsonify(result), status
