"""Espace SuperAdmin > Sauvegardes : liste, téléchargement, demande immédiate,
alertes, et refus pour tout autre rôle (une sauvegarde contient TOUS les
établissements)."""
import gzip
import json
import os
from datetime import datetime, timedelta

import pytest


@pytest.fixture()
def dossiers(appli, tmp_path):
    racine = tmp_path / 'sauvegardes'
    demandes = tmp_path / 'demandes'
    racine.mkdir()
    demandes.mkdir()
    appli.config['SAUVEGARDES_PATH'] = str(racine)
    appli.config['SAUVEGARDES_DEMANDES_PATH'] = str(demandes)
    return racine, demandes


def _creer(racine, nom, contenu=b'-- Dump completed\n', fichiers=True):
    d = racine / nom
    d.mkdir()
    (d / 'base.sql.gz').write_bytes(gzip.compress(contenu))
    if fichiers:
        (d / 'fichiers.tar.gz').write_bytes(b'archive')
    (d / 'infos.json').write_text(json.dumps({'nom': nom, 'tables': 42, 'date': '2026-11-20T02:30:00+01:00'}))
    return d


def _etat(racine, **champs):
    base = {'dernier_statut': 'ok', 'dernier_succes': datetime.now().astimezone().isoformat(),
            'drive_statut': 'ok', 'heure_planifiee': '02:30'}
    base.update(champs)
    (racine / 'etat.json').write_text(json.dumps(base))


@pytest.fixture()
def superadmin(monde, connecter_superadmin):
    return connecter_superadmin()


def test_liste_ignore_dossiers_en_cours_et_inconnus(dossiers, superadmin):
    racine, _ = dossiers
    _creer(racine, '2026-11-19_023000_auto')
    _creer(racine, '2026-11-20_101500_manuelle', fichiers=False)
    (racine / '.en-cours_2026-11-20_120000_manuelle').mkdir()
    (racine / 'nimporte-quoi').mkdir()
    _etat(racine)

    rep = superadmin.get('/api/superadmin/sauvegardes')
    assert rep.status_code == 200, rep.get_json()
    data = rep.get_json()
    assert [s['id'] for s in data['sauvegardes']] == ['2026-11-20_101500_manuelle', '2026-11-19_023000_auto']
    plus_recente = data['sauvegardes'][0]
    assert plus_recente['type'] == 'manuelle' and plus_recente['fichiers_octets'] is None
    assert plus_recente['tables'] == 42
    assert data['en_cours'] is True
    assert data['alertes'] == []


def test_telechargement_base(dossiers, superadmin):
    racine, _ = dossiers
    _creer(racine, '2026-11-20_023000_auto', contenu=b'CREATE TABLE x;\n-- Dump completed\n')
    rep = superadmin.get('/api/superadmin/sauvegardes/2026-11-20_023000_auto/base')
    assert rep.status_code == 200
    assert gzip.decompress(rep.data).startswith(b'CREATE TABLE x;')
    assert 'smallapp_base_2026-11-20_023000_auto.sql.gz' in rep.headers['Content-Disposition']
    assert rep.headers['Cache-Control'] == 'no-store'


@pytest.mark.parametrize('chemin', [
    '/api/superadmin/sauvegardes/..%2F..%2Fetc/base',
    '/api/superadmin/sauvegardes/2026-11-20_023000_auto/infos',
    '/api/superadmin/sauvegardes/2026-11-21_023000_auto/base',
    '/api/superadmin/sauvegardes/2026-11-20_023000_auto/fichiers',
])
def test_telechargement_refuse_chemins_invalides(dossiers, superadmin, chemin):
    racine, _ = dossiers
    _creer(racine, '2026-11-20_023000_auto', fichiers=False)
    assert superadmin.get(chemin).status_code == 404


def test_demande_immediate_deposee_une_seule_fois(dossiers, superadmin):
    _, demandes = dossiers
    assert superadmin.post('/api/superadmin/sauvegardes').status_code == 202
    assert superadmin.post('/api/superadmin/sauvegardes').status_code == 202
    fichiers = [n for n in os.listdir(demandes) if n.endswith('.demande')]
    assert len(fichiers) == 1
    assert superadmin.get('/api/superadmin/sauvegardes').get_json()['demande_en_attente'] is True


def test_alertes(dossiers, superadmin):
    racine, _ = dossiers
    rep = superadmin.get('/api/superadmin/sauvegardes').get_json()
    assert rep['etat'] is None and rep['alertes'][0]['niveau'] == 'danger'

    _creer(racine, '2026-11-18_023000_auto')
    vieux = (datetime.now().astimezone() - timedelta(hours=30)).isoformat()
    _etat(racine, dernier_succes=vieux, drive_statut='non_configure', verif_statut='echec', verif_message='x')
    messages = ' '.join(a['message'] for a in superadmin.get('/api/superadmin/sauvegardes').get_json()['alertes'])
    assert '26 h' in messages
    assert 'Google Drive' in messages
    assert 'restauration' in messages


@pytest.mark.parametrize('role', ['admin_compte', 'censeur_compte', 'enseignant_compte'])
def test_reserve_au_superadmin(dossiers, monde, connecter, role):
    racine, _ = dossiers
    _creer(racine, '2026-11-20_023000_auto')
    client = connecter(getattr(monde, role))
    assert client.get('/api/superadmin/sauvegardes').status_code == 403
    assert client.get('/api/superadmin/sauvegardes/2026-11-20_023000_auto/base').status_code == 403
    assert client.post('/api/superadmin/sauvegardes').status_code == 403
