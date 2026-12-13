# Модуль обновления по кнопке в админке: Docker CLI + compose, curl, jq, rsync, GNU tar.
FROM docker:27-cli
RUN apk add --no-cache curl jq rsync tar git
COPY updater.sh /updater.sh
CMD ["sh", "/updater.sh"]
