# Sauvegardes de smallapp.org

Le conteneur `gestionnaire-backup` sauvegarde **chaque nuit à 02:30** (heure de Douala) :

| Fichier | Contenu |
|---|---|
| `base.sql.gz` | toute la base MySQL (tous les établissements) |
| `fichiers.tar.gz` | volume `storage` : logos, photos d'élèves, bulletins PDF, épreuves |
| `infos.json` | date, tailles, empreinte SHA-256, nombre de tables |

- **Conservation** : 7 jours + 4 semaines (le dimanche) + 6 mois (fin de mois), plus tout ce qui a moins de 48 h.
- **Google Drive** : copie chiffrée de toutes les sauvegardes, après chaque passage. Le fichier et le nom de dossier sont chiffrés : Google ne voit que des noms illisibles.
- **Test de restauration** : chaque dimanche, la sauvegarde est restaurée dans une base jetable puis contrôlée (nombre de tables, migration).
- **Espace SuperAdmin > Sauvegardes** : état, alertes, bouton « Sauvegarder maintenant », téléchargement de la base et des fichiers.

---

## 1. Première mise en place (une fois)

### 1.1 Démarrer le service

```bash
cd /opt/smallapp
git pull
mkdir -p sauvegarde-config && chmod 700 sauvegarde-config
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs backup --tail 20
```

La première sauvegarde part tout de suite si le service démarre après 02:30. À ce stade, la page SuperAdmin affiche « Copie Google Drive non configurée » : c'est normal.

### 1.2 Brancher Google Drive

Prévoir un compte Google qui appartient à la direction de la plateforme (15 Go gratuits). Il faut aussi un PC avec un navigateur et [rclone](https://rclone.org/downloads/) installé (Windows : décompresser le zip, puis ouvrir un terminal dans le dossier).

**a) Créer le remote `gdrive` sur le VPS**

```bash
docker compose -f docker-compose.prod.yml run --rm --entrypoint rclone backup config
```

Réponses :

| Question | Réponse |
|---|---|
| `n) New remote` | `n` |
| `name>` | `gdrive` |
| `Storage>` | `drive` (Google Drive) |
| `client_id>` / `client_secret>` | laisser vide (Entrée) |
| `scope>` | `drive.file` : rclone ne voit que les fichiers qu'il a créés |
| `service_account_file>` | vide |
| `Edit advanced config?` | `n` |
| `Use web browser to automatically authenticate?` | **`n`** (le VPS n'a pas de navigateur) |

rclone affiche alors une commande du type `rclone authorize "drive" "eyJzY29w..."`. **Sur le PC**, lancez exactement cette commande. Le navigateur s'ouvre : connectez-vous au compte Google et acceptez. Le PC affiche ensuite un long jeton `{"access_token":...}` : copiez-le et collez-le dans le terminal du VPS.

Ensuite : `Configure this as a Shared Drive?` → `n`, puis `y` pour valider et `q` pour quitter.

**b) Ajouter le chiffrement (remote `chiffre`)**

Générez deux secrets :

```bash
openssl rand -base64 24   # mot de passe
openssl rand -base64 24   # sel
```

> ⚠️ **Notez ces deux valeurs HORS du VPS** (gestionnaire de mots de passe, et copie papier rangée en lieu sûr). Si le VPS est perdu, ce sont les seules clés qui permettent de relire les copies Google Drive. Sans elles, les sauvegardes sur Drive sont **définitivement illisibles**.

```bash
docker compose -f docker-compose.prod.yml run --rm --entrypoint rclone backup \
  config create chiffre crypt remote=gdrive:smallapp-sauvegardes \
  password='<MOT_DE_PASSE>' password2='<SEL>' --obscure
```

**c) Tester**

```bash
docker compose -f docker-compose.prod.yml exec backup sauvegarde maintenant
docker compose -f docker-compose.prod.yml exec backup sauvegarde lister-drive
docker compose -f docker-compose.prod.yml exec backup sauvegarde verifier
```

Dans Google Drive, un dossier `smallapp-sauvegardes` doit contenir des dossiers aux noms illisibles. La page SuperAdmin doit afficher « Copie Google Drive : OK ».

> Une copie de `sauvegarde-config/rclone.conf` (jeton + clés) peut aussi être rangée hors du VPS : elle évite de refaire 1.2 en cas de reconstruction.

---

## 2. Au quotidien

| Action | Commande (depuis `/opt/smallapp`) |
|---|---|
| Sauvegarde immédiate (ex. avant une migration ou un seed) | `docker compose -f docker-compose.prod.yml exec backup sauvegarde maintenant avant-migration` |
| Lister les sauvegardes du VPS | `docker compose -f docker-compose.prod.yml exec backup sauvegarde lister` |
| Lister celles de Google Drive | `docker compose -f docker-compose.prod.yml exec backup sauvegarde lister-drive` |
| Tester une restauration (sans toucher à la prod) | `docker compose -f docker-compose.prod.yml exec backup sauvegarde verifier` |
| Journal | `docker compose -f docker-compose.prod.yml logs backup --tail 50` |

La page **SuperAdmin > Sauvegardes** affiche une alerte rouge si aucune sauvegarde n'a réussi depuis 26 h, si le test du dimanche a échoué ou si l'envoi Drive est en erreur. **Regardez-la au moins une fois par semaine.**

---

## 3. Restaurer

> La restauration **remplace** la base de production. Une sauvegarde de sécurité de l'état actuel est faite automatiquement juste avant (type « avant-restauration »).

```bash
cd /opt/smallapp
docker compose -f docker-compose.prod.yml exec backup sauvegarde lister
docker compose -f docker-compose.prod.yml stop server          # plus aucune écriture
docker compose -f docker-compose.prod.yml exec backup sauvegarde restaurer 2026-11-20_023000_auto
#   (ajouter --fichiers pour restaurer aussi logos / photos / PDF)
#   tapez RESTAURER pour confirmer
docker compose -f docker-compose.prod.yml start server
```

Au démarrage, `server` applique les migrations : une sauvegarde plus ancienne que le code est donc mise à niveau automatiquement.

### Restaurer UN seul établissement

Chaque sauvegarde est découpée par établissement (`etablissements/<id>/`). Le périmètre de chaque table est décrit dans `perimetre_etablissement.tsv`.

- **Depuis l'interface** : SuperAdmin > Sauvegardes, choisir l'établissement, puis **Restaurer** sur la date voulue et retaper son nom. L'API peut rester démarrée.
- **En ligne de commande** :
  `docker compose -f docker-compose.prod.yml exec backup sauvegarde restaurer-etablissement 2026-11-20_023000_auto 3 --fichiers`

Une sauvegarde de sécurité complète est faite avant la restauration. Ensuite, seules les données de cet établissement sont remplacées, en une transaction : une erreur annule tout. Le journal d'audit est conservé et une ligne « restauration » y est ajoutée.

Pour découper une sauvegarde antérieure à cette fonction : `sauvegarde decouper <nom>`.

### Le VPS est perdu : repartir de Google Drive

1. Nouveau VPS : installer Docker, `git clone` dans `/opt/smallapp`, recréer `.env` (cf. `deploy.env.example`) et les certificats.
2. `docker compose -f docker-compose.prod.yml up -d db backup`
3. Refaire **1.2** avec le même compte Google et **les mêmes mot de passe et sel** (ou remettre l'ancien `rclone.conf` dans `sauvegarde-config/`).
4. Rapatrier puis restaurer :
   ```bash
   docker compose -f docker-compose.prod.yml exec backup sauvegarde lister-drive
   docker compose -f docker-compose.prod.yml exec backup sauvegarde recuperer-drive 2026-11-20_023000_auto
   docker compose -f docker-compose.prod.yml exec backup sauvegarde restaurer 2026-11-20_023000_auto --fichiers
   docker compose -f docker-compose.prod.yml up -d
   ```

### Restaurer un fichier téléchargé depuis l'espace SuperAdmin (sur un autre poste)

```bash
gunzip -c smallapp_base_2026-11-20_023000_auto.sql.gz | mysql -u root -p nom_de_base
tar -xzf smallapp_fichiers_2026-11-20_023000_auto.tar.gz      # crée storage/
```

---

## Réglages (`.env`, facultatifs)

| Variable | Défaut | Rôle |
|---|---|---|
| `BACKUP_HEURE` | `02:30` | heure de la sauvegarde nuitière (Africa/Douala) |

Rotation, jour du test et seuil d'espace disque se règlent dans `docker-compose.prod.yml` (`GARDER_JOURS`, `GARDER_SEMAINES`, `GARDER_MOIS`, `BACKUP_VERIFIER_JOUR`, `ESPACE_MIN_MO`).
