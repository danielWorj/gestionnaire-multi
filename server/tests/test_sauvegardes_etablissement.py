"""Sauvegardes par établissement :
- le périmètre (infra/backup/perimetre_etablissement.tsv), lu par le conteneur
  `backup` pour découper et restaurer UN établissement, couvre toutes les
  tables, dans un ordre compatible avec les suppressions, et ses conditions
  sélectionnent exactement les lignes de l'établissement ;
- l'espace SuperAdmin liste, sert et fait restaurer un établissement."""
import gzip
import json
import os
import re

import pytest
from sqlalchemy import text

from extensions import db

PERIMETRE = os.path.join(os.path.dirname(__file__), '..', '..', 'infra', 'backup', 'perimetre_etablissement.tsv')
MODES = {'donnees', 'journal', 'sessions', 'reference', 'exclu'}


def _perimetre():
    lignes = []
    with open(PERIMETRE, encoding='utf-8') as f:
        for brute in f:
            if not brute.strip() or brute.lstrip().startswith('#'):
                continue
            morceaux = brute.rstrip('\r\n').split('\t')
            if len(morceaux) == 2:   # condition vide (modes reference / exclu)
                morceaux.append('')
            assert len(morceaux) == 3, f'Ligne mal formée (3 colonnes séparées par des tabulations) : {brute!r}'
            lignes.append(tuple(morceaux))
    return lignes


def test_perimetre_couvre_toutes_les_tables(appli):
    tables = [t for t, _, _ in _perimetre()]
    assert len(tables) == len(set(tables)), 'Table en double dans le périmètre'
    attendues = set(db.metadata.tables) | {'alembic_version'}
    manquantes = attendues - set(tables)
    assert not manquantes, f'Tables à ajouter à perimetre_etablissement.tsv : {sorted(manquantes)}'
    assert not set(tables) - attendues, f'Tables inconnues : {sorted(set(tables) - attendues)}'


def test_perimetre_modes_et_ordre():
    vues = set()
    for table, mode, condition in _perimetre():
        assert mode in MODES, f'{table} : mode inconnu {mode!r}'
        if mode in ('donnees', 'journal', 'sessions'):
            assert '{id}' in condition, f'{table} : la condition doit utiliser {{id}}'
            # Chaque table citée doit précéder : la suppression suit l'ordre
            # inverse, une table citée doit encore exister quand on s'en sert.
            for citee in re.findall(r'\b(?:FROM|JOIN)\s+(\w+)', condition, flags=re.I):
                assert citee in vues, f'{table} cite {citee}, qui doit figurer AVANT dans le périmètre'
        else:
            assert not condition.strip(), f'{table} ({mode}) ne prend pas de condition'
        vues.add(table)


def test_toute_table_rattachee_a_un_etablissement_est_restauree(appli):
    """Une table portant etablissement_id ou une clé vers une table restaurée
    ne peut être que restaurée (données) ou volontairement à part."""
    modes = {t: m for t, m, _ in _perimetre()}
    restaurees = {t for t, m in modes.items() if m == 'donnees'}
    for nom, table in db.metadata.tables.items():
        cibles = {fk.column.table.name for fk in table.foreign_keys}
        if 'etablissement_id' in table.c or cibles & restaurees:
            assert modes[nom] in ('donnees', 'journal'), f'{nom} est rattachée à un établissement : mode {modes[nom]}'


def test_conditions_selectionnent_exactement_l_etablissement(monde):
    """Toutes les lignes du jeu d'essai appartiennent à monde.etab : chaque
    condition les sélectionne toutes pour lui, aucune pour un autre id."""
    tables_vues = 0
    for table, mode, condition in _perimetre():
        if mode not in ('donnees', 'journal', 'sessions') or table not in db.metadata.tables:
            continue
        total = db.session.execute(text(f'SELECT COUNT(*) FROM "{table}"')).scalar()
        pour = db.session.execute(
            text(f'SELECT COUNT(*) FROM "{table}" WHERE {condition.replace("{id}", str(monde.etab_id))}')).scalar()
        autre = db.session.execute(
            text(f'SELECT COUNT(*) FROM "{table}" WHERE {condition.replace("{id}", "999999")}')).scalar()
        assert autre == 0, table
        # Sessions et journal ont aussi des lignes de la plateforme (SuperAdmin).
        if mode == 'donnees':
            assert pour == total, f'{table} : {pour} lignes sélectionnées sur {total}'
        else:
            assert pour > 0 or total == 0, table
        tables_vues += total > 0
    assert tables_vues >= 10   # le jeu d'essai remplit bien la plupart des tables


# --- API ---------------------------------------------------------------------

@pytest.fixture()
def dossiers(appli, tmp_path):
    racine = tmp_path / 'sauvegardes'
    demandes = tmp_path / 'demandes'
    racine.mkdir()
    demandes.mkdir()
    appli.config['SAUVEGARDES_PATH'] = str(racine)
    appli.config['SAUVEGARDES_DEMANDES_PATH'] = str(demandes)
    return racine, demandes


NOM = '2026-11-20_023000_auto'


def _creer(racine, etabs=((1, 'Lycée de test', 'TST1'),), fichiers_etab=True):
    d = racine / NOM
    d.mkdir()
    (d / 'base.sql.gz').write_bytes(gzip.compress(b'-- Dump completed\n'))
    (d / 'infos.json').write_text(json.dumps({'nom': NOM, 'tables': 40, 'decoupe': 'ok'}))
    for eid, nom, code in etabs:
        e = d / 'etablissements' / str(eid)
        e.mkdir(parents=True)
        (e / 'base.sql.gz').write_bytes(gzip.compress(f'-- etab {eid}\n'.encode()))
        if fichiers_etab:
            (e / 'fichiers.tar.gz').write_bytes(b'archive')
        (e / 'infos.json').write_text(json.dumps({'id': eid, 'nom': nom, 'code': code, 'eleves': 12}),
                                      encoding='utf-8')
    (d / 'etablissements' / 'pas-un-id').mkdir(parents=True, exist_ok=True)
    return d


@pytest.fixture()
def superadmin(monde, connecter_superadmin):
    return connecter_superadmin()


def test_liste_par_etablissement(dossiers, superadmin, monde):
    racine, _ = dossiers
    _creer(racine, etabs=((monde.etab_id, 'Lycée de test', 'TST1'), (77, 'Ancien collège', 'OLD7')))
    data = superadmin.get('/api/superadmin/sauvegardes').get_json()
    s = data['sauvegardes'][0]
    assert s['decoupe'] == 'ok'
    assert [e['id'] for e in s['etablissements']] == sorted([monde.etab_id, 77])
    ancien = next(e for e in s['etablissements'] if e['id'] == 77)
    assert ancien['nom'] == 'Ancien collège' and ancien['eleves'] == 12 and ancien['fichiers_octets'] == 7
    assert {'id': monde.etab_id, 'nom': 'Lycée de test', 'code': 'TST1'} in data['etablissements']
    assert data['restauration_en_attente'] is False


def test_telechargement_etablissement(dossiers, superadmin):
    racine, _ = dossiers
    _creer(racine)
    rep = superadmin.get(f'/api/superadmin/sauvegardes/{NOM}/etablissements/1/base')
    assert rep.status_code == 200
    assert gzip.decompress(rep.data) == b'-- etab 1\n'
    assert f'smallapp_TST1_base_{NOM}.sql.gz' in rep.headers['Content-Disposition']
    assert rep.headers['Cache-Control'] == 'no-store'


@pytest.mark.parametrize('chemin', [
    f'/api/superadmin/sauvegardes/{NOM}/etablissements/2/base',
    f'/api/superadmin/sauvegardes/{NOM}/etablissements/1/infos',
    f'/api/superadmin/sauvegardes/{NOM}/etablissements/0/base',
    '/api/superadmin/sauvegardes/..%2F..%2Fetc/etablissements/1/base',
    '/api/superadmin/sauvegardes/2026-11-21_023000_auto/etablissements/1/base',
])
def test_telechargement_etablissement_refuse(dossiers, superadmin, chemin):
    racine, _ = dossiers
    _creer(racine)
    assert superadmin.get(chemin).status_code == 404


def test_restauration_exige_le_nom(dossiers, superadmin):
    racine, demandes = dossiers
    _creer(racine)
    url = f'/api/superadmin/sauvegardes/{NOM}/etablissements/1/restaurer'
    assert superadmin.post(url, json={'confirmation': 'Lycée'}).status_code == 400
    assert superadmin.post(url, json={}).status_code == 400
    assert not os.listdir(demandes)
    assert superadmin.post(f'/api/superadmin/sauvegardes/{NOM}/etablissements/9/restaurer',
                           json={'confirmation': 'Lycée de test'}).status_code == 404


def test_restauration_deposee_une_seule_fois(dossiers, superadmin):
    racine, demandes = dossiers
    _creer(racine)
    url = f'/api/superadmin/sauvegardes/{NOM}/etablissements/1/restaurer'
    rep = superadmin.post(url, json={'confirmation': '  lycée   DE test ', 'fichiers': True})
    assert rep.status_code == 202, rep.get_json()
    (fichier,) = [n for n in os.listdir(demandes) if n.endswith('.restauration')]
    contenu = (demandes / fichier).read_text(encoding='utf-8').splitlines()
    assert f'sauvegarde={NOM}' in contenu and 'etablissement=1' in contenu and 'fichiers=1' in contenu
    assert any(re.fullmatch(r'auteur=\d+', ligne) for ligne in contenu)
    assert superadmin.get('/api/superadmin/sauvegardes').get_json()['restauration_en_attente'] is True
    assert superadmin.post(url, json={'confirmation': 'Lycée de test'}).status_code == 409


def test_restauration_refusee_si_en_cours(dossiers, superadmin):
    racine, demandes = dossiers
    _creer(racine)
    (racine / 'etat.json').write_text(json.dumps({'restauration_statut': 'en_cours'}))
    rep = superadmin.post(f'/api/superadmin/sauvegardes/{NOM}/etablissements/1/restaurer',
                          json={'confirmation': 'Lycée de test'})
    assert rep.status_code == 409
    assert not os.listdir(demandes)


@pytest.mark.parametrize('role', ['admin_compte', 'censeur_compte'])
def test_par_etablissement_reserve_au_superadmin(dossiers, monde, connecter, role):
    racine, demandes = dossiers
    _creer(racine)
    client = connecter(getattr(monde, role))
    assert client.get(f'/api/superadmin/sauvegardes/{NOM}/etablissements/1/base').status_code == 403
    assert client.post(f'/api/superadmin/sauvegardes/{NOM}/etablissements/1/restaurer',
                       json={'confirmation': 'Lycée de test'}).status_code == 403
    assert not os.listdir(demandes)
