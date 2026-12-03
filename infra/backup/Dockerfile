# Conteneur de sauvegarde — cf. infra/backup/sauvegarde.sh et infra/backup/README.md
#
# Basé sur la même image que la base (mysql:8.0) : mysqldump et mysql sont
# exactement de la même version que le serveur, sans souci d'authentification
# caching_sha2_password ni de dialecte SQL.
FROM mysql:8.0

# rclone : copie chiffrée vers Google Drive. Version figée (pas de « latest »).
ARG RCLONE_VERSION=v1.68.2
ARG TARGETARCH=amd64

RUN microdnf install -y tar gzip unzip findutils tzdata \
    && microdnf clean all \
    && curl -fsSL -o /tmp/rclone.zip \
       "https://downloads.rclone.org/${RCLONE_VERSION}/rclone-${RCLONE_VERSION}-linux-${TARGETARCH}.zip" \
    && unzip -q /tmp/rclone.zip -d /tmp \
    && mv /tmp/rclone-*/rclone /usr/local/bin/rclone \
    && chmod 755 /usr/local/bin/rclone \
    && rm -rf /tmp/rclone*

COPY sauvegarde.sh /usr/local/bin/sauvegarde
# Périmètre d'un établissement (découpage et restauration par établissement).
COPY perimetre_etablissement.tsv /usr/local/share/sauvegarde/perimetre_etablissement.tsv
RUN chmod 755 /usr/local/bin/sauvegarde

ENV RCLONE_CONFIG=/config/rclone/rclone.conf \
    TZ=Africa/Douala

# Remplace l'entrypoint de mysql : ce conteneur ne lance PAS de serveur MySQL.
ENTRYPOINT ["/usr/local/bin/sauvegarde"]
CMD ["boucle"]
