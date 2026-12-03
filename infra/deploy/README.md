# Déploiement automatique (CI/CD)

## Fonctionnement

| Événement | Ce qui tourne |
|---|---|
| Pull request, push sur une autre branche | `ci.yml` : tests pytest, lint + build du front, build des images Docker |
| Push sur `main` | `deploy.yml` : la même CI, puis, si tout est vert, déploiement sur le VPS |
| Bouton « Run workflow » (Actions > Déployer en production) | Redéploie `main` à la main |

Déploiement sur le VPS (`/opt/smallapp`) :

1. `git fetch` puis `git merge --ff-only <commit testé>` : le VPS reçoit exactement le commit qui a passé la CI. Si quelqu'un a modifié des fichiers suivis par git directement sur le VPS, le déploiement s'arrête au lieu de les écraser.
2. `infra/deploy/deployer.sh` : sauvegarde `avant-deploiement-<commit>`, build, `up -d`, puis attente de `/api/health` (5 min max, migrations comprises).

Un commit qui ne touche que des `.md` ou `conception/` ne redéploie pas.

## Mise en place (une seule fois)

### 1. Clé SSH de déploiement (sur le PC)

```bash
ssh-keygen -t ed25519 -f ~/.ssh/smallapp_deploy -N "" -C "github-actions-deploy"
ssh-copy-id -i ~/.ssh/smallapp_deploy.pub -o "IdentityFile ~/.ssh/id_contabo" root@<IP_DU_VPS>
```

Cette clé ne sert qu'au déploiement : on pourra la révoquer sans toucher à votre clé personnelle.

### 2. Le VPS doit pouvoir lire le dépôt GitHub

Sur le VPS :

```bash
cd /opt/smallapp
git remote -v          # doit pointer vers github.com/danielWorj/gestionnaire-multi
git fetch origin main  # doit réussir sans demander de mot de passe
```

Si `git fetch` demande un mot de passe (dépôt privé), créer une « deploy key » en lecture seule :

```bash
ssh-keygen -t ed25519 -f ~/.ssh/github_smallapp -N "" -C "vps-smallapp"
cat ~/.ssh/github_smallapp.pub   # à coller dans GitHub > Settings > Deploy keys (sans « Allow write access »)
cat >> ~/.ssh/config <<'EOF'
Host github.com
  IdentityFile ~/.ssh/github_smallapp
EOF
git remote set-url origin git@github.com:danielWorj/gestionnaire-multi.git
git fetch origin main
```

Vérifier aussi que `git status` est propre sur le VPS (aucun fichier suivi modifié), sinon le premier déploiement s'arrêtera.

### 3. Identité du VPS

Les clés publiques d'hôte du VPS sont écrites dans `deploy.yml` (étape « Clé SSH et identité du VPS ») : `ssh` refuse toute autre machine. Si le VPS est réinstallé ou remplacé, le déploiement échoue avec `REMOTE HOST IDENTIFICATION HAS CHANGED` : remplacer ces lignes par la sortie de `ssh-keyscan <IP_DU_VPS>`.

### 4. Secrets GitHub

GitHub > Settings > Secrets and variables > Actions > « New repository secret » :

| Secret | Valeur |
|---|---|
| `VPS_HOST` | IP du VPS |
| `VPS_USER` | `root` (ou l'utilisateur qui possède `/opt/smallapp`, membre du groupe `docker`) |
| `VPS_SSH_KEY` | contenu complet de `~/.ssh/smallapp_deploy` (la clé **privée**) |

Optionnel, dans le même écran : « Required reviewers » pour qu'un déploiement attende un clic de validation, et « Deployment branches » limité à `main`.

### 5. Premier essai

Actions > Déployer en production > Run workflow. Ensuite, chaque push sur `main` déploie tout seul.

## En cas d'échec

- **CI rouge** : rien n'est déployé, la prod reste sur la version précédente.
- **`fatal: detected dubious ownership in repository`** : `/opt/smallapp` n'appartient plus à root (cas d'un envoi de fichiers depuis un PC). Corriger avec `chown root:root /opt/smallapp` (fait le 03/12/2026).
- **`nginx -t` en échec** : `infra/nginx/smallapp.conf` sert aussi SenIci (`senici.smallapp.org`). Le déploiement s'arrête avant de redémarrer quoi que ce soit, donc les deux sites restent en ligne. Corriger le fichier dans le dépôt, jamais seulement sur le VPS.
- **`git merge --ff-only` refusé** : des fichiers ont été modifiés sur le VPS. Les regarder avec `git status` / `git diff`, les committer dans le dépôt ou les annuler, puis relancer.
- **API qui ne répond pas après le redémarrage** : les 80 dernières lignes des logs `server` sont dans le journal de l'action. Pour revenir à la version précédente :

  ```bash
  cd /opt/smallapp
  git log --oneline -5
  git checkout <commit_précédent>
  bash infra/deploy/deployer.sh
  ```

  Si une migration de base a déjà tourné, restaurer plutôt la sauvegarde `avant-deploiement-<commit>` (procédure : `infra/backup/README.md`). Revenir ensuite sur `main` (`git checkout main`) une fois le correctif poussé.
