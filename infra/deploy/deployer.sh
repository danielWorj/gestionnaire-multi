#!/usr/bin/env bash
# Mise en production sur le VPS, à lancer depuis /opt/smallapp une fois le
# code à jour (git). Appelé par .github/workflows/deploy.yml, utilisable
# aussi à la main :
#
#   cd /opt/smallapp && git pull --ff-only && bash infra/deploy/deployer.sh
#
# Étapes : sauvegarde -> build -> redémarrage -> contrôle de santé de l'API.
# Les migrations de base s'appliquent au démarrage du conteneur server.
set -euo pipefail

cd "$(dirname "$0")/../.."
COMPOSE="docker compose -f docker-compose.prod.yml"
COMMIT=$(git rev-parse --short HEAD)

if [ ! -f .env ]; then
  echo "::error::.env absent dans $(pwd) (modèle : deploy.env.example)"
  exit 1
fi

echo "== Sauvegarde avant déploiement (${COMMIT}) =="
if [ -n "$($COMPOSE ps --status running -q backup 2>/dev/null)" ]; then
  $COMPOSE exec -T backup sauvegarde maintenant "avant-deploiement-${COMMIT}"
else
  echo "::warning::Conteneur backup absent ou arrêté : pas de sauvegarde avant ce déploiement."
fi

echo "== Build des images =="
$COMPOSE build

# infra/nginx/smallapp.conf sert aussi SenIci : une erreur dedans couperait
# les deux sites. On la teste avant de toucher aux conteneurs.
# Si le conteneur server est arrêté (ex. déploiement précédent raté), son
# nom ne se résout pas et nginx -t échouerait à tort : on le simule.
echo "== Vérification de la configuration nginx =="
$COMPOSE run --rm --no-deps -T --entrypoint sh nginx -c \
  'getent hosts server >/dev/null || echo "127.0.0.1 server" >> /etc/hosts; nginx -t'

echo "== Redémarrage =="
$COMPOSE up -d --remove-orphans
# smallapp.conf est monté comme fichier : nginx ne voit une nouvelle version
# qu'après un redémarrage (git remplace le fichier, l'ancien reste monté).
$COMPOSE restart nginx

echo "== Contrôle de santé (migrations comprises, 5 min max) =="
for _ in $(seq 1 60); do
  if $COMPOSE exec -T server python -c "import urllib.request; urllib.request.urlopen('http://localhost:5000/api/health', timeout=5)" 2>/dev/null; then
    echo "API OK — ${COMMIT} en production"
    $COMPOSE ps
    docker image prune -f >/dev/null
    exit 0
  fi
  sleep 5
done

echo "::error::L'API ne répond pas après 5 min"
$COMPOSE ps
$COMPOSE logs server --tail 80
exit 1
