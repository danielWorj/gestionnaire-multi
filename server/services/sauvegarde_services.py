"""Sauvegardes de la plateforme (espace SuperAdmin > Sauvegardes).

Les sauvegardes sont PRODUITES par le conteneur `backup`
(infra/backup/sauvegarde.sh) : l'API ne fait que les lister, servir leurs
fichiers en téléchargement, et déposer une demande « Sauvegarder maintenant ».

Arborescence lue (volume monté en lecture seule côté API) :
    <SAUVEGARDES_PATH>/etat.json                      état du dernier passage
    <SAUVEGARDES_PATH>/AAAA-MM-JJ_HHMMSS_<type>/
        base.sql.gz  fichiers.tar.gz  infos.json
        etablissements/<id>/base.sql.gz  fichiers.tar.gz  infos.json
Un dossier préfixé « .en-cours_ » est une sauvegarde en cours de création :
il n'est jamais listé.

Par établissement : chaque sauvegarde est découpée par le conteneur (une
base et une archive de fichiers par établissement, cf. perimetre_etablissement.tsv).
La restauration d'UN établissement est exécutée par le conteneur `backup`
(seul à disposer des droits root sur MySQL) : l'API dépose une demande
« .restauration » et lit le résultat dans etat.json.
"""
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone

from flask import current_app

NOM_RE = re.compile(r'^(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})(\d{2})_([a-z0-9-]{1,30})$')
ETAB_RE = re.compile(r'^[1-9]\d{0,9}$')

# Fichier téléchargeable -> (nom sur disque, extension proposée, type MIME)
FICHIERS = {
    'base': ('base.sql.gz', 'sql.gz', 'application/gzip'),
    'fichiers': ('fichiers.tar.gz', 'tar.gz', 'application/gzip'),
}

# Au-delà, la sauvegarde nuitière est considérée comme manquée.
DELAI_ALERTE = timedelta(hours=26)


def _dossier():
    return current_app.config['SAUVEGARDES_PATH']


def _dossier_demandes():
    return current_app.config['SAUVEGARDES_DEMANDES_PATH']


def _lire_json(chemin):
    try:
        with open(chemin, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _date_iso(valeur):
    if not valeur:
        return None
    try:
        return datetime.fromisoformat(valeur)
    except ValueError:
        return None


def _taille(chemin):
    try:
        return os.path.getsize(chemin)
    except OSError:
        return None


def _decrire_etablissements(nom):
    """Établissements découpés dans la sauvegarde `nom` (nom et code tels
    qu'ils étaient au moment de la sauvegarde)."""
    racine = os.path.join(_dossier(), nom, 'etablissements')
    try:
        ids = os.listdir(racine)
    except OSError:
        return []
    resultat = []
    for n in ids:
        if not ETAB_RE.match(n):
            continue
        dossier = os.path.join(racine, n)
        infos = _lire_json(os.path.join(dossier, 'infos.json'))
        base = _taille(os.path.join(dossier, FICHIERS['base'][0]))
        if infos is None or base is None:
            continue
        resultat.append({
            'id': int(n),
            'nom': infos.get('nom'),
            'code': infos.get('code'),
            'eleves': infos.get('eleves'),
            'base_octets': base,
            'fichiers_octets': _taille(os.path.join(dossier, FICHIERS['fichiers'][0])),
        })
    return sorted(resultat, key=lambda e: e['id'])


def _decrire(nom):
    m = NOM_RE.match(nom)
    if not m:
        return None
    dossier = os.path.join(_dossier(), nom)
    if not os.path.isdir(dossier):
        return None
    infos = _lire_json(os.path.join(dossier, 'infos.json')) or {}
    a, mo, j, h, mi, s, type_ = m.groups()
    return {
        'id': nom,
        'date': infos.get('date') or f'{a}-{mo}-{j}T{h}:{mi}:{s}',
        'type': type_,
        'base_octets': _taille(os.path.join(dossier, FICHIERS['base'][0])),
        'fichiers_octets': _taille(os.path.join(dossier, FICHIERS['fichiers'][0])),
        'tables': infos.get('tables'),
        'base_sha256': infos.get('base_sha256'),
        'decoupe': infos.get('decoupe'),
        'etablissements': _decrire_etablissements(nom),
    }


def _alertes(etat, sauvegardes):
    alertes = []
    if etat is None:
        alertes.append({'niveau': 'danger', 'message': "Le service de sauvegarde n'a encore jamais tourné "
                                                        "(conteneur « backup » absent ou arrêté)."})
        return alertes
    if etat.get('dernier_statut') == 'echec':
        alertes.append({'niveau': 'danger',
                        'message': f"La dernière sauvegarde a échoué : {etat.get('dernier_message') or 'erreur inconnue'}"})
    succes = _date_iso(etat.get('dernier_succes'))
    if succes is None and not sauvegardes:
        alertes.append({'niveau': 'danger', 'message': 'Aucune sauvegarde réussie pour le moment.'})
    elif succes is not None and datetime.now(succes.tzinfo or timezone.utc) - succes > DELAI_ALERTE:
        alertes.append({'niveau': 'danger',
                        'message': "Aucune sauvegarde réussie depuis plus de 26 h : vérifiez le conteneur « backup »."})
    statut_drive = etat.get('drive_statut')
    if statut_drive == 'non_configure':
        alertes.append({'niveau': 'warning', 'message': "La copie vers Google Drive n'est pas configurée : "
                                                         "les sauvegardes ne sont que sur le serveur."})
    elif statut_drive == 'echec':
        alertes.append({'niveau': 'warning',
                        'message': f"La dernière copie vers Google Drive a échoué : {etat.get('drive_message') or ''}".strip()})
    if etat.get('verif_statut') == 'echec':
        alertes.append({'niveau': 'danger',
                        'message': f"Le dernier test de restauration a échoué : {etat.get('verif_message') or ''}".strip()})
    return alertes


def demande_en_attente():
    try:
        return any(n.endswith('.demande') for n in os.listdir(_dossier_demandes()))
    except OSError:
        return False


def restauration_en_attente():
    try:
        return any(n.endswith('.restauration') for n in os.listdir(_dossier_demandes()))
    except OSError:
        return False


def _etablissements_actuels():
    from models.structure_models import Etablissement
    return [{'id': e.id, 'nom': e.nom, 'code': e.code}
            for e in Etablissement.query.order_by(Etablissement.nom).all()]


def lister_sauvegardes():
    dossier = _dossier()
    try:
        noms = sorted(os.listdir(dossier), reverse=True)
    except OSError:
        noms = []
    sauvegardes = [d for d in (_decrire(n) for n in noms) if d]
    etat = _lire_json(os.path.join(dossier, 'etat.json'))
    en_cours = (etat or {}).get('dernier_statut') == 'en_cours' or any(n.startswith('.en-cours_') for n in noms)
    return {
        'etat': etat,
        'en_cours': en_cours,
        'demande_en_attente': demande_en_attente(),
        'restauration_en_attente': restauration_en_attente(),
        'alertes': _alertes(etat, sauvegardes),
        'sauvegardes': sauvegardes,
        'etablissements': _etablissements_actuels(),
    }


def demander_sauvegarde(auteur):
    """Dépose une demande traitée par le conteneur `backup` (sous ~20 s)."""
    if demande_en_attente():
        return {'message': 'Une sauvegarde est déjà demandée.'}, 202
    dossier = _dossier_demandes()
    try:
        os.makedirs(dossier, exist_ok=True)
        chemin = os.path.join(dossier, f'{uuid.uuid4().hex}.demande')
        with open(chemin + '.tmp', 'w', encoding='utf-8') as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} par {auteur}\n")
        os.replace(chemin + '.tmp', chemin)
    except OSError:
        current_app.logger.exception('Dépôt de la demande de sauvegarde impossible')
        return {'erreur': "Impossible de transmettre la demande au service de sauvegarde."}, 503
    return {'message': 'Sauvegarde demandée : elle démarre dans moins d’une minute.'}, 202


def fichier_sauvegarde(sauvegarde_id, quoi):
    """(chemin, nom de téléchargement, mimetype) ou None. `sauvegarde_id` est
    validé par expression régulière : aucune traversée de répertoire."""
    if quoi not in FICHIERS or not NOM_RE.match(sauvegarde_id or ''):
        return None
    nom_disque, extension, mimetype = FICHIERS[quoi]
    chemin = os.path.join(_dossier(), sauvegarde_id, nom_disque)
    if not os.path.isfile(chemin):
        return None
    return chemin, f'smallapp_{quoi}_{sauvegarde_id}.{extension}', mimetype


def _dossier_etablissement(sauvegarde_id, etablissement_id):
    """Dossier etablissements/<id>/ d'une sauvegarde, ou None. Les deux
    identifiants sont validés : aucune traversée de répertoire."""
    if not NOM_RE.match(sauvegarde_id or '') or not ETAB_RE.match(str(etablissement_id)):
        return None
    dossier = os.path.join(_dossier(), sauvegarde_id, 'etablissements', str(int(etablissement_id)))
    if not os.path.isfile(os.path.join(dossier, FICHIERS['base'][0])):
        return None
    return dossier


def fichier_sauvegarde_etablissement(sauvegarde_id, etablissement_id, quoi):
    """(chemin, nom de téléchargement, mimetype) ou None."""
    if quoi not in FICHIERS:
        return None
    dossier = _dossier_etablissement(sauvegarde_id, etablissement_id)
    if not dossier:
        return None
    nom_disque, extension, mimetype = FICHIERS[quoi]
    chemin = os.path.join(dossier, nom_disque)
    if not os.path.isfile(chemin):
        return None
    infos = _lire_json(os.path.join(dossier, 'infos.json')) or {}
    code = re.sub(r'[^A-Za-z0-9]', '', str(infos.get('code') or '')) or f'etab{int(etablissement_id)}'
    return chemin, f'smallapp_{code}_{quoi}_{sauvegarde_id}.{extension}', mimetype


def _normaliser(texte):
    return ' '.join(str(texte or '').split()).casefold()


def demander_restauration(sauvegarde_id, etablissement_id, data, auteur_id):
    """Dépose une demande de restauration d'UN établissement, exécutée par le
    conteneur `backup` (sauvegarde de sécurité, puis remplacement de ses
    seules données en une transaction). Confirmation : le nom de
    l'établissement, tel qu'il figure dans la sauvegarde, doit être retapé."""
    dossier = _dossier_etablissement(sauvegarde_id, etablissement_id)
    if not dossier:
        return {'erreur': "Cette sauvegarde ne contient pas cet établissement."}, 404
    infos = _lire_json(os.path.join(dossier, 'infos.json')) or {}
    nom = infos.get('nom') or ''
    data = data or {}
    if not nom or _normaliser(data.get('confirmation')) != _normaliser(nom):
        return {'erreur': "Le nom saisi ne correspond pas à celui de l'établissement."}, 400

    etat = _lire_json(os.path.join(_dossier(), 'etat.json')) or {}
    if restauration_en_attente() or etat.get('restauration_statut') == 'en_cours':
        return {'erreur': 'Une restauration est déjà en cours : attendez sa fin.'}, 409

    fichiers = 1 if data.get('fichiers') else 0
    contenu = (f'sauvegarde={sauvegarde_id}\n'
               f'etablissement={int(etablissement_id)}\n'
               f'fichiers={fichiers}\n'
               f'auteur={int(auteur_id)}\n'
               f"demande_le={datetime.now().isoformat(timespec='seconds')}\n")
    try:
        os.makedirs(_dossier_demandes(), exist_ok=True)
        chemin = os.path.join(_dossier_demandes(), f'{uuid.uuid4().hex}.restauration')
        with open(chemin + '.tmp', 'w', encoding='utf-8') as f:
            f.write(contenu)
        os.replace(chemin + '.tmp', chemin)
    except OSError:
        current_app.logger.exception('Dépôt de la demande de restauration impossible')
        return {'erreur': "Impossible de transmettre la demande au service de sauvegarde."}, 503
    return {'message': f"Restauration de « {nom} » demandée : elle démarre dans moins d'une minute, "
                       "après une sauvegarde de sécurité."}, 202
