#!/usr/bin/env bash
# =============================================================================
# Sauvegarde de smallapp.org — base MySQL + fichiers (logos, photos, PDF...)
#
#   sauvegarde boucle                 (défaut) planificateur : chaque nuit à
#                                     BACKUP_HEURE + sauvegardes demandées
#                                     depuis l'espace SuperAdmin
#   sauvegarde maintenant [libelle]   sauvegarde immédiate (ex. avant migration)
#   sauvegarde lister                 sauvegardes présentes sur le VPS
#   sauvegarde verifier [nom]         restaure dans une base temporaire et
#                                     contrôle (la plus récente par défaut)
#   sauvegarde restaurer <nom> [--fichiers] [--oui]
#                                     REMPLACE la base de prod par <nom>
#   sauvegarde envoyer                renvoie tout vers Google Drive
#   sauvegarde lister-drive           sauvegardes présentes sur Google Drive
#   sauvegarde recuperer-drive <nom>  rapatrie <nom> depuis Google Drive
#   sauvegarde decouper <nom>         (re)découpe <nom> par établissement
#   sauvegarde restaurer-etablissement <nom> <id> [--fichiers] [--oui]
#                                     REMPLACE les données de l'établissement
#                                     <id> par celles de <nom>, sans toucher
#                                     aux autres (l'API peut rester démarrée)
#
# Une sauvegarde = un dossier /sauvegardes/AAAA-MM-JJ_HHMMSS_<type>/ :
#   base.sql.gz      dump complet (mysqldump --single-transaction)
#   fichiers.tar.gz  contenu du volume storage du serveur
#   infos.json       date, type, tailles, empreinte, nb de tables
#   etablissements/<id>/base.sql.gz      schéma + données de CET établissement
#   etablissements/<id>/fichiers.tar.gz  ses photos, épreuves, bulletins, logo
#   etablissements/<id>/infos.json       nom, code, élèves, tailles
# Le périmètre d'un établissement (table par table) est décrit dans
# perimetre_etablissement.tsv.
# Le dossier est construit sous un nom « .en-cours_… » puis renommé : un
# dossier sans ce préfixe est toujours COMPLET.
#
# Conservation : 7 jours, 4 semaines, 6 mois (+ tout ce qui a moins de 48 h).
# Google Drive : miroir chiffré (remote rclone « crypt ») du dossier local.
# Procédure complète : infra/backup/README.md
# =============================================================================
set -uo pipefail

DOSSIER=${DOSSIER_SAUVEGARDES:-/sauvegardes}
DEMANDES=${DOSSIER_DEMANDES:-/sauvegardes-demandes}
STORAGE_PARENT=${DOSSIER_STORAGE_PARENT:-/donnees}   # contient storage/
DB_HOST=${DB_HOST:-db}
DB_NAME=${DB_NAME:-gestionnairedb}
BACKUP_HEURE=${BACKUP_HEURE:-02:30}
GARDER_JOURS=${GARDER_JOURS:-7}
GARDER_SEMAINES=${GARDER_SEMAINES:-4}
GARDER_MOIS=${GARDER_MOIS:-6}
VERIFIER_JOUR=${BACKUP_VERIFIER_JOUR:-7}            # 1=lundi … 7=dimanche
DRIVE_REMOTE=${DRIVE_REMOTE:-chiffre:}
ESPACE_MIN_MO=${ESPACE_MIN_MO:-500}
BASE_VERIF=verif_restauration
PERIMETRE=${PERIMETRE_ETABLISSEMENT:-/usr/local/share/sauvegarde/perimetre_etablissement.tsv}
BASE_DECOUPE=decoupe_etablissements
BASE_RESTAU=restau_etablissement
# Dossiers de storage/ rangés par établissement : storage/<dossier>/<id>/
DOSSIERS_PAR_ETAB=(photos_eleves epreuves bulletins)

ETAT_ENV="$DOSSIER/etat.env"
ETAT_JSON="$DOSSIER/etat.json"
VERROU="$DOSSIER/.verrou"

export MYSQL_PWD="${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD manquant}"
MYSQL_OPTS=(-h "$DB_HOST" -uroot --default-character-set=utf8mb4)

log() { echo "[$(date '+%F %T')] $*"; }
maintenant_iso() { date '+%Y-%m-%dT%H:%M:%S%:z'; }

# --- État (lu par l'espace SuperAdmin via etat.json) ------------------------
DERNIER_JOUR_AUTO=''
DERNIERE_TENTATIVE=''; DERNIER_STATUT=''; DERNIER_MESSAGE=''; DERNIER_SUCCES=''
DRIVE_STATUT=''; DRIVE_MESSAGE=''; DRIVE_DERNIER_ENVOI=''
VERIF_STATUT=''; VERIF_MESSAGE=''; VERIF_DATE=''
RESTAU_STATUT=''; RESTAU_MESSAGE=''; RESTAU_DATE=''; RESTAU_ETABLISSEMENT=''; RESTAU_SAUVEGARDE=''

charger_etat() {
    # shellcheck disable=SC1090
    [ -f "$ETAT_ENV" ] && . "$ETAT_ENV"
    return 0
}

_nettoyer() { printf '%s' "$1" | tr -d "'\"\\\\" | tr '\n\r\t' '   ' | cut -c1-300; }
_json() { printf '"%s"' "$(_nettoyer "$1")"; }

ecrire_etat() {
    local v
    {
        for v in DERNIER_JOUR_AUTO DERNIERE_TENTATIVE DERNIER_STATUT DERNIER_MESSAGE DERNIER_SUCCES \
                 DRIVE_STATUT DRIVE_MESSAGE DRIVE_DERNIER_ENVOI VERIF_STATUT VERIF_MESSAGE VERIF_DATE \
                 RESTAU_STATUT RESTAU_MESSAGE RESTAU_DATE RESTAU_ETABLISSEMENT RESTAU_SAUVEGARDE; do
            printf "%s='%s'\n" "$v" "$(_nettoyer "${!v}")"
        done
    } > "$ETAT_ENV.tmp" && mv -f "$ETAT_ENV.tmp" "$ETAT_ENV"

    cat > "$ETAT_JSON.tmp" <<EOF
{
  "heure_planifiee": $(_json "$BACKUP_HEURE"),
  "conservation": {"jours": $GARDER_JOURS, "semaines": $GARDER_SEMAINES, "mois": $GARDER_MOIS},
  "derniere_tentative": $(_json "$DERNIERE_TENTATIVE"),
  "dernier_statut": $(_json "$DERNIER_STATUT"),
  "dernier_message": $(_json "$DERNIER_MESSAGE"),
  "dernier_succes": $(_json "$DERNIER_SUCCES"),
  "drive_statut": $(_json "$DRIVE_STATUT"),
  "drive_message": $(_json "$DRIVE_MESSAGE"),
  "drive_dernier_envoi": $(_json "$DRIVE_DERNIER_ENVOI"),
  "verif_statut": $(_json "$VERIF_STATUT"),
  "verif_message": $(_json "$VERIF_MESSAGE"),
  "verif_date": $(_json "$VERIF_DATE"),
  "restauration_statut": $(_json "$RESTAU_STATUT"),
  "restauration_message": $(_json "$RESTAU_MESSAGE"),
  "restauration_date": $(_json "$RESTAU_DATE"),
  "restauration_etablissement": $(_json "$RESTAU_ETABLISSEMENT"),
  "restauration_sauvegarde": $(_json "$RESTAU_SAUVEGARDE"),
  "mis_a_jour": $(_json "$(maintenant_iso)")
}
EOF
    mv -f "$ETAT_JSON.tmp" "$ETAT_JSON"
}

# --- Verrou (une seule opération à la fois) ---------------------------------
prendre_verrou() {
    local essais=0
    while ! mkdir "$VERROU" 2>/dev/null; do
        # Verrou orphelin (conteneur tué en pleine sauvegarde) : > 3 h.
        if [ -n "$(find "$VERROU" -maxdepth 0 -mmin +180 2>/dev/null)" ]; then
            log "Verrou orphelin supprimé."
            rmdir "$VERROU" 2>/dev/null || rm -rf "$VERROU"
            continue
        fi
        essais=$((essais + 1))
        if [ "$essais" -ge 120 ]; then
            log "ERREUR : une autre opération de sauvegarde est en cours (verrou $VERROU)."
            return 1
        fi
        sleep 5
    done
    trap 'rmdir "$VERROU" 2>/dev/null' EXIT
}
rendre_verrou() { rmdir "$VERROU" 2>/dev/null; trap - EXIT; }

# --- Outils -----------------------------------------------------------------
taille() { stat -c %s "$1" 2>/dev/null || echo 0; }

lister_completes() {
    # Plus récente d'abord. Nom : AAAA-MM-JJ_HHMMSS_<type>
    find "$DOSSIER" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended \
        -regex '.*/[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}_[a-z0-9-]+' -printf '%f\n' | sort -r
}

epoch_de() {
    local n=$1
    date -d "${n:0:10} ${n:11:2}:${n:13:2}:${n:15:2}" +%s
}

attendre_base() {
    local i
    for i in $(seq 1 60); do
        mysqladmin "${MYSQL_OPTS[@]}" ping >/dev/null 2>&1 && return 0
        sleep 5
    done
    return 1
}

# --- Sauvegarde -------------------------------------------------------------
_sauvegarder() {
    local type=$1 nom tmp libre_mo nb_tables fin
    nom="$(date +%F_%H%M%S)_${type}"
    tmp="$DOSSIER/.en-cours_$nom"

    libre_mo=$(df -Pm "$DOSSIER" | awk 'NR==2 {print $4}')
    if [ "${libre_mo:-0}" -lt "$ESPACE_MIN_MO" ]; then
        echo "Espace disque insuffisant sur le VPS (${libre_mo} Mo libres, minimum ${ESPACE_MIN_MO} Mo)."
        return 1
    fi
    if ! attendre_base; then
        echo "La base MySQL ne répond pas."
        return 1
    fi

    mkdir -p "$tmp" || { echo "Impossible de créer $tmp"; return 1; }

    log "Dump de la base $DB_NAME…"
    if ! mysqldump "${MYSQL_OPTS[@]}" --single-transaction --quick --routines --triggers --events \
            --set-gtid-purged=OFF --no-tablespaces --hex-blob "$DB_NAME" 2>"$tmp/mysqldump.err" \
            | gzip -6 > "$tmp/base.sql.gz"; then
        echo "mysqldump a échoué : $(head -c 300 "$tmp/mysqldump.err")"
        rm -rf "$tmp"; return 1
    fi
    # Un dump interrompu ne se termine pas par cette ligne.
    fin=$(gzip -dc "$tmp/base.sql.gz" | tail -n 1)
    if ! gzip -t "$tmp/base.sql.gz" || [[ "$fin" != "-- Dump completed"* ]]; then
        echo "Dump incomplet ou corrompu."
        rm -rf "$tmp"; return 1
    fi
    rm -f "$tmp/mysqldump.err"

    log "Archive des fichiers…"
    if [ -d "$STORAGE_PARENT/storage" ]; then
        if ! tar -C "$STORAGE_PARENT" -czf "$tmp/fichiers.tar.gz" storage 2>"$tmp/tar.err"; then
            echo "Archive des fichiers en échec : $(head -c 300 "$tmp/tar.err")"
            rm -rf "$tmp"; return 1
        fi
        rm -f "$tmp/tar.err"
    else
        log "ATTENTION : $STORAGE_PARENT/storage absent, fichiers non sauvegardés."
    fi

    nb_tables=$(mysql "${MYSQL_OPTS[@]}" -N -e \
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='${DB_NAME}'" 2>/dev/null || echo 0)

    # Découpage par établissement : un échec n'invalide PAS la sauvegarde
    # globale (toujours restaurable en entier), il est signalé dans infos.json.
    local decoupe='ok' sortie_decoupe
    log "Découpage par établissement…"
    if ! sortie_decoupe=$(_decouper "$tmp" "$tmp/etablissements" 2>&1); then
        decoupe="echec : $(echo "$sortie_decoupe" | tail -n 1)"
        rm -rf "$tmp/etablissements"
        log "ATTENTION : découpage par établissement en échec : $sortie_decoupe"
    elif [ -n "$sortie_decoupe" ]; then
        log "$sortie_decoupe"
    fi

    cat > "$tmp/infos.json" <<EOF
{
  "nom": "$nom",
  "type": "$type",
  "date": "$(maintenant_iso)",
  "base_octets": $(taille "$tmp/base.sql.gz"),
  "base_sha256": "$(sha256sum "$tmp/base.sql.gz" | cut -d' ' -f1)",
  "fichiers_octets": $(taille "$tmp/fichiers.tar.gz"),
  "tables": ${nb_tables:-0},
  "decoupe": $(_json "$decoupe")
}
EOF
    mv "$tmp" "$DOSSIER/$nom" || { echo "Renommage final impossible."; return 1; }
    SAUVEGARDE_CREEE=$nom
    return 0
}

sauvegarder() {
    local type=${1:-manuelle} sortie
    SAUVEGARDE_CREEE=''
    log "=== Sauvegarde ($type) ==="
    DERNIERE_TENTATIVE=$(maintenant_iso)
    DERNIER_STATUT='en_cours'; DERNIER_MESSAGE=''
    ecrire_etat

    sortie=$(_sauvegarder "$type" 2>&1 | tee /dev/stderr | tail -n 1; exit "${PIPESTATUS[0]}")
    local code=$?
    # _sauvegarder tourne dans un sous-shell (capture) : on relit son résultat.
    SAUVEGARDE_CREEE=$(lister_completes | head -n 1)
    if [ $code -ne 0 ]; then
        DERNIER_STATUT='echec'; DERNIER_MESSAGE=$sortie
        ecrire_etat
        log "ÉCHEC : $sortie"
        return 1
    fi
    DERNIER_STATUT='ok'; DERNIER_MESSAGE="Sauvegarde $SAUVEGARDE_CREEE"; DERNIER_SUCCES=$(maintenant_iso)
    ecrire_etat
    log "OK : $SAUVEGARDE_CREEE ($(du -sh "$DOSSIER/$SAUVEGARDE_CREEE" | cut -f1))"
    return 0
}

# --- Rotation : 7 jours / 4 semaines / 6 mois -------------------------------
rotation() {
    local maintenant nom jour semaine mois garder
    declare -A jours=() semaines=() mois_vus=()
    maintenant=$(date +%s)

    # Dossiers temporaires abandonnés (> 1 jour)
    find "$DOSSIER" -mindepth 1 -maxdepth 1 -type d -name '.en-cours_*' -mmin +1440 -exec rm -rf {} + 2>/dev/null
    find "$DOSSIER" -mindepth 1 -maxdepth 1 -type d -name '.decoupe_fichiers.*' -mmin +1440 -exec rm -rf {} + 2>/dev/null

    while read -r nom; do
        [ -z "$nom" ] && continue
        jour=${nom:0:10}
        semaine=$(date -d "$jour" +%G-%V)
        mois=${nom:0:7}
        garder=0
        [ $((maintenant - $(epoch_de "$nom"))) -lt $((48 * 3600)) ] && garder=1
        # La plus récente de chaque jour / semaine / mois, pour les N derniers.
        if [ -z "${jours[$jour]+x}" ] && [ ${#jours[@]} -lt "$GARDER_JOURS" ]; then
            jours[$jour]=$nom; garder=1
        fi
        if [ -z "${semaines[$semaine]+x}" ] && [ ${#semaines[@]} -lt "$GARDER_SEMAINES" ]; then
            semaines[$semaine]=$nom; garder=1
        fi
        if [ -z "${mois_vus[$mois]+x}" ] && [ ${#mois_vus[@]} -lt "$GARDER_MOIS" ]; then
            mois_vus[$mois]=$nom; garder=1
        fi
        if [ $garder -eq 0 ]; then
            log "Rotation : suppression de $nom"
            rm -rf "${DOSSIER:?}/$nom"
        fi
    done < <(lister_completes)
}

# --- Google Drive -----------------------------------------------------------
drive_configure() {
    [ -s "${RCLONE_CONFIG:-}" ] && rclone listremotes 2>/dev/null | grep -qx "$DRIVE_REMOTE"
}

envoyer_drive() {
    if ! drive_configure; then
        DRIVE_STATUT='non_configure'
        DRIVE_MESSAGE="Remote rclone $DRIVE_REMOTE absent : copie Google Drive non configurée (cf. infra/backup/README.md)."
        ecrire_etat
        log "$DRIVE_MESSAGE"
        return 0
    fi
    # Garde-fou : ne jamais synchroniser un dossier local vide (cela
    # effacerait les copies distantes).
    if [ -z "$(lister_completes | head -n 1)" ]; then
        DRIVE_STATUT='echec'; DRIVE_MESSAGE='Aucune sauvegarde locale complète : envoi annulé.'
        ecrire_etat; log "$DRIVE_MESSAGE"; return 1
    fi
    log "Envoi vers Google Drive ($DRIVE_REMOTE)…"
    local sortie
    # --max-delete : si la rotation locale s'emballe, Drive n'est pas vidé.
    if sortie=$(rclone sync "$DOSSIER" "$DRIVE_REMOTE" \
            --exclude '.en-cours_*/**' --exclude '/.verrou/**' --exclude '/etat.*'             --exclude '/.decoupe_fichiers.*/**' --exclude '.etablissements-en-cours/**' \
            --max-delete 30 --drive-use-trash=false \
            --transfers 2 --retries 5 --low-level-retries 20 --contimeout 60s --timeout 10m \
            --stats-one-line --stats 0 2>&1); then
        DRIVE_STATUT='ok'; DRIVE_MESSAGE=''; DRIVE_DERNIER_ENVOI=$(maintenant_iso)
        ecrire_etat; log "Google Drive : OK"; return 0
    fi
    DRIVE_STATUT='echec'; DRIVE_MESSAGE=$(echo "$sortie" | grep -i 'error\|erreur\|failed' | tail -n 1)
    [ -z "$DRIVE_MESSAGE" ] && DRIVE_MESSAGE=$(echo "$sortie" | tail -n 1)
    ecrire_etat
    log "Google Drive : ÉCHEC"; echo "$sortie" | tail -n 20
    return 1
}

# --- Vérification : restauration dans une base jetable ----------------------
verifier() {
    local nom=${1:-$(lister_completes | head -n 1)} attendu obtenu migration_src migration_dump
    VERIF_DATE=$(maintenant_iso)
    if [ -z "$nom" ] || [ ! -f "$DOSSIER/$nom/base.sql.gz" ]; then
        VERIF_STATUT='echec'; VERIF_MESSAGE="Sauvegarde introuvable : ${nom:-aucune}"
        ecrire_etat; log "$VERIF_MESSAGE"; return 1
    fi
    log "Vérification de $nom (restauration dans $BASE_VERIF)…"
    mysql "${MYSQL_OPTS[@]}" -e "DROP DATABASE IF EXISTS \`$BASE_VERIF\`; CREATE DATABASE \`$BASE_VERIF\`;" || {
        VERIF_STATUT='echec'; VERIF_MESSAGE='Création de la base de vérification impossible.'; ecrire_etat; return 1; }

    if ! gzip -dc "$DOSSIER/$nom/base.sql.gz" | mysql "${MYSQL_OPTS[@]}" "$BASE_VERIF" 2>/tmp/verif.err; then
        VERIF_STATUT='echec'; VERIF_MESSAGE="Restauration de $nom en échec : $(head -c 200 /tmp/verif.err)"
        mysql "${MYSQL_OPTS[@]}" -e "DROP DATABASE IF EXISTS \`$BASE_VERIF\`;"
        ecrire_etat; log "$VERIF_MESSAGE"; return 1
    fi
    attendu=$(sed -n 's/.*"tables": *\([0-9]*\).*/\1/p' "$DOSSIER/$nom/infos.json")
    obtenu=$(mysql "${MYSQL_OPTS[@]}" -N -e \
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$BASE_VERIF'")
    migration_dump=$(mysql "${MYSQL_OPTS[@]}" -N -e "SELECT version_num FROM \`$BASE_VERIF\`.alembic_version" 2>/dev/null)
    migration_src=$(mysql "${MYSQL_OPTS[@]}" -N -e "SELECT version_num FROM \`$DB_NAME\`.alembic_version" 2>/dev/null)
    mysql "${MYSQL_OPTS[@]}" -e "DROP DATABASE IF EXISTS \`$BASE_VERIF\`;"

    if [ -z "$obtenu" ] || [ "$obtenu" -eq 0 ] || { [ -n "$attendu" ] && [ "$obtenu" != "$attendu" ]; }; then
        VERIF_STATUT='echec'; VERIF_MESSAGE="$nom : $obtenu tables restaurées sur ${attendu:-?} attendues."
        ecrire_etat; log "$VERIF_MESSAGE"; return 1
    fi
    if [ -f "$DOSSIER/$nom/fichiers.tar.gz" ] && ! tar -tzf "$DOSSIER/$nom/fichiers.tar.gz" >/dev/null 2>&1; then
        VERIF_STATUT='echec'; VERIF_MESSAGE="$nom : archive des fichiers illisible."
        ecrire_etat; log "$VERIF_MESSAGE"; return 1
    fi
    VERIF_STATUT='ok'
    VERIF_MESSAGE="$nom restaurée : $obtenu tables, migration ${migration_dump:-?}"
    [ "$migration_dump" != "$migration_src" ] && VERIF_MESSAGE="$VERIF_MESSAGE (prod : ${migration_src:-?})"
    ecrire_etat; log "Vérification OK : $VERIF_MESSAGE"
    return 0
}

# --- Restauration (REMPLACE la prod) ----------------------------------------
restaurer() {
    local nom='' fichiers=0 oui=0 a reponse
    for a in "$@"; do
        case "$a" in
            --fichiers) fichiers=1 ;;
            --oui) oui=1 ;;
            *) nom=$a ;;
        esac
    done
    if [ -z "$nom" ] || [ ! -f "$DOSSIER/$nom/base.sql.gz" ]; then
        echo "Usage : sauvegarde restaurer <nom> [--fichiers] [--oui]"
        echo "Sauvegardes disponibles :"; lister_completes
        return 1
    fi
    echo "ATTENTION : la base « $DB_NAME » va être REMPLACÉE par la sauvegarde $nom."
    [ $fichiers -eq 1 ] && echo "Les fichiers (logos, photos, PDF) seront aussi restaurés."
    echo "Arrêtez d'abord l'API : docker compose -f docker-compose.prod.yml stop server"
    if [ $oui -eq 0 ]; then
        read -r -p "Tapez RESTAURER pour confirmer : " reponse
        [ "$reponse" = "RESTAURER" ] || { echo "Annulé."; return 1; }
    fi

    log "Sauvegarde de sécurité de l'état actuel avant restauration…"
    if ! sauvegarder avant-restauration; then
        echo "Sauvegarde de sécurité impossible : restauration annulée."
        return 1
    fi

    log "Restauration de la base…"
    mysql "${MYSQL_OPTS[@]}" -e "DROP DATABASE IF EXISTS \`$DB_NAME\`; CREATE DATABASE \`$DB_NAME\`;" || return 1
    if ! gzip -dc "$DOSSIER/$nom/base.sql.gz" | mysql "${MYSQL_OPTS[@]}" "$DB_NAME"; then
        log "ÉCHEC de la restauration. Sauvegarde de sécurité : $SAUVEGARDE_CREEE"
        return 1
    fi
    if [ $fichiers -eq 1 ] && [ -f "$DOSSIER/$nom/fichiers.tar.gz" ]; then
        log "Restauration des fichiers…"
        tar -C "$STORAGE_PARENT" -xzf "$DOSSIER/$nom/fichiers.tar.gz" || return 1
    fi
    log "Restauration terminée. Relancez l'API : docker compose -f docker-compose.prod.yml start server"
    log "(En cas de besoin, l'état d'avant est dans la sauvegarde $SAUVEGARDE_CREEE.)"
}

# --- Par établissement : outils ---------------------------------------------
# Lignes utiles du périmètre : « table<TAB>mode<TAB>condition ».
perimetre() { grep -v -e '^[[:space:]]*#' -e '^[[:space:]]*$' "$PERIMETRE"; }
condition() { printf '%s' "${1//\{id\}/$2}"; }
tables_de() {
    mysql "${MYSQL_OPTS[@]}" -N -B -e \
        "SELECT table_name FROM information_schema.tables WHERE table_schema='$1'"
}
supprimer_base() { mysql "${MYSQL_OPTS[@]}" -e "DROP DATABASE IF EXISTS \`$1\`;" 2>/dev/null; }
charger_dans() {   # <base> <dump.sql.gz>
    mysql "${MYSQL_OPTS[@]}" -e "DROP DATABASE IF EXISTS \`$1\`; CREATE DATABASE \`$1\` CHARACTER SET utf8mb4;" \
        && gzip -dc "$2" | mysql "${MYSQL_OPTS[@]}" "$1"
}
nom_valide() { [[ "$1" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}_[a-z0-9-]+$ ]]; }

# --- Découpage par établissement --------------------------------------------
# Le dump global est chargé dans une base jetable (même instantané que la
# sauvegarde), puis chaque établissement en est extrait selon le périmètre.
_decouper_un() {   # <dossier> <id> <code> <logo> <tables présentes> <fichiers extraits|''>
    local d=$1 id=$2 code=$3 logo=$4 presentes=$5 fichiers_tmp=$6 nom eleves chemins=() sous
    mkdir -p "$d" || return 1
    nom=$(mysql "${MYSQL_OPTS[@]}" -N -B --raw -e "SELECT nom FROM etablissement WHERE id = $id" "$BASE_DECOUPE") || return 1
    eleves=$(mysql "${MYSQL_OPTS[@]}" -N -B -e "SELECT COUNT(*) FROM eleve WHERE etablissement_id = $id" "$BASE_DECOUPE" 2>/dev/null)
    [[ "$eleves" =~ ^[0-9]+$ ]] || eleves=0

    # Schéma complet, puis les lignes de l'établissement table par table :
    # le fichier se recharge seul dans une base vide.
    (
        mysqldump "${MYSQL_OPTS[@]}" --no-data --skip-triggers --set-gtid-purged=OFF --no-tablespaces \
            "$BASE_DECOUPE" || exit 1
        while IFS=$'\t' read -r table mode cond <&3; do
            grep -qx "$table" <<<"$presentes" || continue
            case "$mode" in
                donnees|journal) filtre=(--where="$(condition "$cond" "$id")") ;;
                reference) filtre=() ;;
                *) continue ;;
            esac
            mysqldump "${MYSQL_OPTS[@]}" --no-create-info --skip-triggers --skip-lock-tables --skip-add-locks \
                --set-gtid-purged=OFF --no-tablespaces --hex-blob "${filtre[@]}" "$BASE_DECOUPE" "$table" || exit 1
        done 3< <(perimetre)
    ) | gzip -6 > "$d/base.sql.gz"
    [ "${PIPESTATUS[0]}" -eq 0 ] || return 1

    if [ -n "$fichiers_tmp" ]; then
        for sous in "${DOSSIERS_PAR_ETAB[@]}"; do
            [ -d "$fichiers_tmp/storage/$sous/$id" ] && chemins+=("storage/$sous/$id")
        done
        if [ -n "$logo" ] && [[ "$logo" != */* ]] && [ -f "$fichiers_tmp/storage/logos/$logo" ]; then
            chemins+=("storage/logos/$logo")
        fi
        if [ ${#chemins[@]} -gt 0 ]; then
            tar -C "$fichiers_tmp" -czf "$d/fichiers.tar.gz" "${chemins[@]}" || return 1
        fi
    fi

    cat > "$d/infos.json" <<EOF
{
  "id": $id,
  "nom": $(_json "$nom"),
  "code": $(_json "$code"),
  "eleves": $eleves,
  "base_octets": $(taille "$d/base.sql.gz"),
  "base_sha256": "$(sha256sum "$d/base.sql.gz" | cut -d' ' -f1)",
  "fichiers_octets": $(if [ -f "$d/fichiers.tar.gz" ]; then taille "$d/fichiers.tar.gz"; else echo null; fi)
}
EOF
}

_decouper() {   # <dossier de la sauvegarde> <dossier de destination>
    local src=$1 dest=$2 err presentes table hors='' fichiers_tmp='' id code logo code_retour=0
    [ -r "$PERIMETRE" ] || { echo "Périmètre $PERIMETRE introuvable."; return 1; }
    [ -f "$src/base.sql.gz" ] || { echo "$src/base.sql.gz introuvable."; return 1; }
    err=$(mktemp)
    if ! charger_dans "$BASE_DECOUPE" "$src/base.sql.gz" 2>"$err"; then
        echo "Chargement du dump impossible : $(head -c 200 "$err")"
        rm -f "$err"; supprimer_base "$BASE_DECOUPE"; return 1
    fi
    presentes=$(tables_de "$BASE_DECOUPE")
    for table in $presentes; do
        perimetre | cut -f1 | grep -qx "$table" || hors="$hors $table"
    done
    [ -n "$hors" ] && echo "ATTENTION : tables absentes de perimetre_etablissement.tsv (non découpées) :$hors"

    # Fichiers : ceux de CETTE sauvegarde (archive globale), pas ceux du disque.
    if [ -f "$src/fichiers.tar.gz" ]; then
        fichiers_tmp=$(mktemp -d "$DOSSIER/.decoupe_fichiers.XXXXXX")
        if ! tar -C "$fichiers_tmp" -xzf "$src/fichiers.tar.gz" 2>"$err"; then
            echo "Archive des fichiers illisible : $(head -c 200 "$err")"
            rm -rf "$fichiers_tmp" "$err"; supprimer_base "$BASE_DECOUPE"; return 1
        fi
    fi

    rm -rf "$dest" && mkdir -p "$dest"
    while IFS=$'\t' read -r id code logo <&3; do
        if ! _decouper_un "$dest/$id" "$id" "$code" "$logo" "$presentes" "$fichiers_tmp" 2>"$err"; then
            echo "Établissement $id : $(tail -c 300 "$err")"
            code_retour=1; break
        fi
    done 3< <(mysql "${MYSQL_OPTS[@]}" -N -B -e \
                "SELECT id, code, IFNULL(logo, '') FROM etablissement ORDER BY id" "$BASE_DECOUPE")

    [ -n "$fichiers_tmp" ] && rm -rf "$fichiers_tmp"
    rm -f "$err"
    supprimer_base "$BASE_DECOUPE"
    return $code_retour
}

# Découpe (à nouveau) une sauvegarde existante, ex. une sauvegarde antérieure
# à cette fonctionnalité.
decouper() {
    local nom=${1:-} sortie infos
    if ! nom_valide "$nom" || [ ! -f "$DOSSIER/$nom/base.sql.gz" ]; then
        echo "Usage : sauvegarde decouper <nom>"; lister_completes; return 1
    fi
    log "Découpage de $nom par établissement…"
    if ! sortie=$(_decouper "$DOSSIER/$nom" "$DOSSIER/$nom/.etablissements-en-cours" 2>&1); then
        rm -rf "$DOSSIER/$nom/.etablissements-en-cours"
        log "ÉCHEC : $sortie"; return 1
    fi
    [ -n "$sortie" ] && log "$sortie"
    rm -rf "$DOSSIER/$nom/etablissements"
    mv "$DOSSIER/$nom/.etablissements-en-cours" "$DOSSIER/$nom/etablissements" || return 1
    infos="$DOSSIER/$nom/infos.json"
    if grep -q '"decoupe"' "$infos"; then
        sed -i 's/"decoupe": *"[^"]*"/"decoupe": "ok"/' "$infos"
    else
        sed -i 's/^}$/, "decoupe": "ok"\n}/' "$infos"
    fi
    log "OK : $(ls "$DOSSIER/$nom/etablissements" | wc -l) établissement(s)."
}

# --- Restauration d'UN établissement ----------------------------------------
# Dans UNE transaction : fermeture des sessions de ses comptes, suppression de
# ses lignes actuelles (ordre inverse du périmètre), réinsertion de celles de
# la sauvegarde avec leurs identifiants d'origine (jamais réattribués à un
# autre établissement : auto-incrément MySQL). Le journal d'audit n'est pas
# touché ; une ligne « restauration » y est ajoutée. Colonnes : celles
# communes à la sauvegarde et à la base actuelle (une colonne ajoutée depuis
# prend sa valeur par défaut). Toute erreur annule tout.
insertion_sql() {   # <table> -> INSERT … SELECT depuis la base jetable
    mysql "${MYSQL_OPTS[@]}" -N -B --raw -e "SET SESSION group_concat_max_len = 1000000;
SELECT CONCAT('INSERT INTO ', CHAR(96), r.table_name, CHAR(96), ' (',
       GROUP_CONCAT(CONCAT(CHAR(96), r.column_name, CHAR(96)) ORDER BY r.ordinal_position SEPARATOR ', '),
       ') SELECT ',
       GROUP_CONCAT(CONCAT(CHAR(96), r.column_name, CHAR(96)) ORDER BY r.ordinal_position SEPARATOR ', '),
       ' FROM ', CHAR(96), '$BASE_RESTAU', CHAR(96), '.', CHAR(96), r.table_name, CHAR(96), ';')
FROM information_schema.columns r
JOIN information_schema.columns p
  ON p.table_schema = '$DB_NAME' AND p.table_name = r.table_name AND p.column_name = r.column_name
WHERE r.table_schema = '$BASE_RESTAU' AND r.table_name = '$1' AND p.extra NOT LIKE '%GENERATED%'
GROUP BY r.table_name"
}

_echec_restau() {
    RESTAU_STATUT='echec'; RESTAU_MESSAGE=$1
    ecrire_etat
    log "ÉCHEC de la restauration : $1"
    supprimer_base "$BASE_RESTAU"
    return 1
}

restaurer_etablissement() {
    local nom='' id='' fichiers=0 oui=0 auteur='' a reponse d libelle err sql securite \
          prod_tables restau_tables sous auteur_sql
    for a in "$@"; do
        case "$a" in
            --fichiers) fichiers=1 ;;
            --oui) oui=1 ;;
            --auteur=*) auteur=${a#--auteur=} ;;
            *) if [ -z "$nom" ]; then nom=$a; else id=$a; fi ;;
        esac
    done
    if ! nom_valide "$nom" || ! [[ "$id" =~ ^[0-9]+$ ]]; then
        echo "Usage : sauvegarde restaurer-etablissement <nom> <id> [--fichiers] [--oui]"
        return 1
    fi
    [[ "$auteur" =~ ^[0-9]+$ ]] || auteur=''
    d="$DOSSIER/$nom/etablissements/$id"
    RESTAU_DATE=$(maintenant_iso); RESTAU_ETABLISSEMENT=$id; RESTAU_SAUVEGARDE=$nom
    [ -f "$d/base.sql.gz" ] || { _echec_restau "La sauvegarde $nom ne contient pas l'établissement n° $id."; return 1; }
    [ -r "$PERIMETRE" ] || { _echec_restau "Périmètre $PERIMETRE introuvable."; return 1; }
    libelle=$(sed -n 's/.*"nom": *"\([^"]*\)".*/\1/p' "$d/infos.json" 2>/dev/null | head -n 1)
    libelle=${libelle:-établissement n° $id}

    echo "ATTENTION : les données de « $libelle » vont être REMPLACÉES par celles de la sauvegarde $nom."
    [ $fichiers -eq 1 ] && echo "Ses fichiers (photos, épreuves, bulletins, logo) aussi."
    echo "Les autres établissements ne sont pas touchés."
    if [ $oui -eq 0 ]; then
        read -r -p "Tapez RESTAURER pour confirmer : " reponse
        [ "$reponse" = "RESTAURER" ] || { echo "Annulé."; return 1; }
    fi

    RESTAU_STATUT='en_cours'; RESTAU_MESSAGE="Restauration de « $libelle » depuis $nom…"
    ecrire_etat; log "$RESTAU_MESSAGE"

    log "Sauvegarde de sécurité de l'état actuel…"
    if ! sauvegarder avant-restauration; then
        _echec_restau "Sauvegarde de sécurité impossible : restauration annulée, rien n'a été modifié."
        return 1
    fi
    securite=$SAUVEGARDE_CREEE

    err=$(mktemp); sql=$(mktemp)
    if ! charger_dans "$BASE_RESTAU" "$d/base.sql.gz" 2>"$err"; then
        _echec_restau "Lecture de la sauvegarde impossible : $(head -c 200 "$err")"
        rm -f "$err" "$sql"; return 1
    fi
    if [ "$(mysql "${MYSQL_OPTS[@]}" -N -B -e "SELECT COUNT(*) FROM etablissement WHERE id = $id" "$BASE_RESTAU")" != 1 ]; then
        _echec_restau "La sauvegarde de l'établissement n° $id est incohérente (fiche absente)."
        rm -f "$err" "$sql"; return 1
    fi
    prod_tables=$(tables_de "$DB_NAME")
    restau_tables=$(tables_de "$BASE_RESTAU")
    if [ -n "$auteur" ]; then
        auteur_sql="'superadmin', $auteur, (SELECT s.nom FROM super_admin s WHERE s.id = $auteur)"
    else
        auteur_sql="'systeme', NULL, 'Ligne de commande (conteneur backup)'"
    fi

    if ! (
        echo "SET NAMES utf8mb4;"
        echo "SET FOREIGN_KEY_CHECKS = 0;"
        echo "START TRANSACTION;"
        while IFS=$'\t' read -r table mode cond <&3; do
            case "$mode" in donnees|sessions) ;; *) continue ;; esac
            grep -qx "$table" <<<"$prod_tables" || continue
            printf 'DELETE FROM `%s` WHERE %s;\n' "$table" "$(condition "$cond" "$id")"
        done 3< <(perimetre | tac)
        while IFS=$'\t' read -r table mode cond <&3; do
            [ "$mode" = donnees ] || continue
            grep -qx "$table" <<<"$prod_tables" || continue
            grep -qx "$table" <<<"$restau_tables" || continue
            insertion_sql "$table" || exit 1
        done 3< <(perimetre)
        if grep -qx journal_audit <<<"$prod_tables"; then
            printf "INSERT INTO journal_audit (horodatage, action, table_nom, ligne_id, etablissement_id, auteur_type, auteur_id, auteur_nom, changements) VALUES (UTC_TIMESTAMP(), 'restauration', 'etablissement', '%s', %s, %s, JSON_OBJECT('sauvegarde', '%s', 'fichiers', %s, 'sauvegarde_securite', '%s'));\n" \
                "$id" "$id" "$auteur_sql" "$nom" "$fichiers" "$securite"
        fi
        echo "COMMIT;"
    ) > "$sql" 2>"$err"; then
        _echec_restau "Préparation de la restauration impossible : $(head -c 200 "$err")"
        rm -f "$err" "$sql"; return 1
    fi

    log "Remplacement des données de « $libelle »…"
    # mysql s'arrête à la première erreur et ferme la connexion : la
    # transaction est alors annulée, la base reste dans son état actuel.
    if ! mysql "${MYSQL_OPTS[@]}" "$DB_NAME" < "$sql" 2>"$err"; then
        _echec_restau "Restauration annulée, aucune donnée modifiée : $(head -c 250 "$err")"
        rm -f "$err" "$sql"; return 1
    fi
    rm -f "$sql"
    supprimer_base "$BASE_RESTAU"

    if [ $fichiers -eq 1 ]; then
        log "Restauration des fichiers…"
        for sous in "${DOSSIERS_PAR_ETAB[@]}"; do
            rm -rf "${STORAGE_PARENT:?}/storage/$sous/$id"
        done
        if [ -f "$d/fichiers.tar.gz" ] && ! tar -C "$STORAGE_PARENT" -xzf "$d/fichiers.tar.gz" 2>"$err"; then
            _echec_restau "Données restaurées, mais pas les fichiers : $(head -c 200 "$err") (état précédent : sauvegarde $securite)"
            rm -f "$err"; return 1
        fi
    fi
    rm -f "$err"

    RESTAU_STATUT='ok'
    RESTAU_MESSAGE="« $libelle » restauré depuis la sauvegarde $nom$([ $fichiers -eq 1 ] && echo ', fichiers compris'). État précédent conservé dans $securite."
    ecrire_etat
    log "OK : $RESTAU_MESSAGE"
    return 0
}

# --- Planificateur ----------------------------------------------------------
cycle_complet() {
    local type=$1
    prendre_verrou || return 1
    if sauvegarder "$type"; then
        rotation
        if [ "$type" = auto ] && [ "$(date +%u)" = "$VERIFIER_JOUR" ]; then
            verifier "$SAUVEGARDE_CREEE"
        fi
    fi
    envoyer_drive
    rendre_verrou
}

restauration_demandee() {
    local fichier=$1 r_nom r_id r_fichiers r_auteur options=()
    r_nom=$(sed -n 's/^sauvegarde=//p' "$fichier" | head -n 1 | tr -d '\r')
    r_id=$(sed -n 's/^etablissement=//p' "$fichier" | head -n 1 | tr -d '\r')
    r_fichiers=$(sed -n 's/^fichiers=//p' "$fichier" | head -n 1 | tr -d '\r')
    r_auteur=$(sed -n 's/^auteur=//p' "$fichier" | head -n 1 | tr -d '\r')
    rm -f "$fichier"
    log "Demande de restauration reçue : établissement ${r_id:-?} depuis ${r_nom:-?} (SuperAdmin #${r_auteur:-?})"
    [ "$r_fichiers" = 1 ] && options+=(--fichiers)
    if ! prendre_verrou; then
        RESTAU_STATUT='echec'; RESTAU_DATE=$(maintenant_iso); RESTAU_ETABLISSEMENT=$r_id; RESTAU_SAUVEGARDE=$r_nom
        RESTAU_MESSAGE='Une autre opération de sauvegarde est en cours : restauration non lancée, redemandez-la.'
        ecrire_etat; return 1
    fi
    restaurer_etablissement "$r_nom" "$r_id" --oui --auteur="$r_auteur" "${options[@]}"
    rendre_verrou
}

boucle() {
    local heure_hm aujourd_hui demande
    heure_hm=${BACKUP_HEURE/:/}
    log "Planificateur démarré : sauvegarde chaque jour à $BACKUP_HEURE (${TZ:-UTC})."
    drive_configure && log "Google Drive : $DRIVE_REMOTE configuré." \
                    || log "Google Drive : NON configuré (copie hors VPS inactive)."
    ecrire_etat
    while true; do
        aujourd_hui=$(date +%F)
        if [ "$aujourd_hui" != "$DERNIER_JOUR_AUTO" ] && [ "$(date +%H%M)" -ge "$heure_hm" ]; then
            DERNIER_JOUR_AUTO=$aujourd_hui
            ecrire_etat
            cycle_complet auto
        fi
        # Demandes déposées par l'API (bouton « Sauvegarder maintenant »).
        demande=$(find "$DEMANDES" -maxdepth 1 -type f -name '*.demande' 2>/dev/null | head -n 1)
        if [ -n "$demande" ]; then
            log "Demande reçue : $(cat "$demande" 2>/dev/null)"
            rm -f "$DEMANDES"/*.demande
            cycle_complet manuelle
        fi
        # Restauration d'un établissement demandée depuis l'espace SuperAdmin
        # (fichier « clé=valeur » ; chaque valeur est revalidée ici).
        demande=$(find "$DEMANDES" -maxdepth 1 -type f -name '*.restauration' 2>/dev/null | sort | head -n 1)
        if [ -n "$demande" ]; then
            restauration_demandee "$demande"
        fi
        sleep 20
    done
}

# --- Entrée -----------------------------------------------------------------
mkdir -p "$DOSSIER" "$DEMANDES"
charger_etat

commande=${1:-boucle}; shift || true
case "$commande" in
    boucle) boucle ;;
    maintenant)
        type=$(echo "${1:-manuelle}" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9\n' '-' | cut -c1-30)
        cycle_complet "$type" ;;
    lister)
        for n in $(lister_completes); do echo "$n  $(du -sh "$DOSSIER/$n" | cut -f1)"; done ;;
    verifier) prendre_verrou && verifier "${1:-}"; r=$?; rendre_verrou; exit $r ;;
    restaurer) prendre_verrou && restaurer "$@"; r=$?; rendre_verrou; exit $r ;;
    envoyer) prendre_verrou && envoyer_drive; r=$?; rendre_verrou; exit $r ;;
    lister-drive) rclone lsf --dirs-only "$DRIVE_REMOTE" ;;
    recuperer-drive)
        [ -n "${1:-}" ] || { echo "Usage : sauvegarde recuperer-drive <nom>"; exit 1; }
        rclone copy "$DRIVE_REMOTE$1" "$DOSSIER/$1" --progress ;;
    decouper) prendre_verrou && decouper "${1:-}"; r=$?; rendre_verrou; exit $r ;;
    restaurer-etablissement) prendre_verrou && restaurer_etablissement "$@"; r=$?; rendre_verrou; exit $r ;;
    *) sed -n '3,37p' "$0"; exit 1 ;;
esac
