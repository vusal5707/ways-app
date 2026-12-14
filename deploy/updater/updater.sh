#!/bin/sh
# Обновление Ways App по кнопке в админке (контейнер updater). Тот же механизм, что в CyberWays.
#
# Только этот контейнер видит Docker (сокет /var/run/docker.sock); сайт — нет.
# Сайт лишь кладёт запрос в общий том state (.updater/request.json): «проверить» или «обновить».
# Обновление — всегда до последнего коммита ветки UPDATE_BRANCH из UPDATE_REPO на GitHub:
#   1) копия базы (pg_dump) и архив текущего кода в backups/ — видео не копируются;
#   2) скачивание архива нужного коммита, замена кода (.env и backups/ не трогаются);
#   3) сборка образов, миграции, перезапуск; 4) проверка, что сайт отвечает.
# Если сборка, миграции или проверка не прошли — база и код возвращаются из копий и сервис перезапускается.
set -u

DIR="${APP_DIR:-/opt/ways-app}"
STATE=/app/state/.updater
BACKUPS="$DIR/backups"
REPO="${UPDATE_REPO:-}"
BRANCH="${UPDATE_BRANCH:-main}"
TOKEN="${UPDATE_GITHUB_TOKEN:-}"
APP_UID="${APP_UID:-10001}"
CHECK_EVERY="${UPDATE_CHECK_MINUTES:-30}"
LOG="$STATE/update.log"
WORK=/tmp/ways-update
DB_USER="${POSTGRES_USER:-ways}"
DB_NAME="${POSTGRES_DB:-ways}"

mkdir -p "$STATE"
chown "$APP_UID:$APP_UID" "$STATE" 2>/dev/null || true
chmod 755 "$STATE"

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
clean() { printf '%s' "$1" | tr -d '"\\\r' | tr '\n\t' '  ' | cut -c1-400; }
log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*" >> "$LOG"; }

dc() { docker compose --project-directory "$DIR" -f "$DIR/docker-compose.yml" "$@"; }

put() { # файл json — атомарно и читаемо для админки
    printf '%s\n' "$2" > "$STATE/$1.tmp" && chmod 644 "$STATE/$1.tmp" && mv "$STATE/$1.tmp" "$STATE/$1"
}

status() { # state step message from to started
    put status.json "$(printf '{"state":"%s","step":"%s","message":"%s","from":"%s","to":"%s","started_at":"%s","updated_at":"%s"}' \
        "$1" "$2" "$(clean "$3")" "$4" "$5" "$6" "$(now)")"
}

current_commit() {
    c="$(tr -dc 0-9a-f < "$DIR/.deployed-commit" 2>/dev/null | cut -c1-40)"
    if [ "${#c}" -ne 40 ] && [ -d "$DIR/.git" ]; then
        c="$(git -C "$DIR" rev-parse HEAD 2>/dev/null | tr -dc 0-9a-f | cut -c1-40)"
    fi
    printf '%s' "$c"
}

gh() { # путь API GitHub → stdout
    if [ -n "$TOKEN" ]; then
        curl -fsSL --max-time 60 -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json" \
            "https://api.github.com/repos/$REPO/$1"
    else
        curl -fsSL --max-time 60 -H "Accept: application/vnd.github+json" "https://api.github.com/repos/$REPO/$1"
    fi
}

# → LATEST, LATEST_MSG, LATEST_DATE; код возврата 1 и CHECK_ERR при ошибке
fetch_latest() {
    CHECK_ERR=""
    if [ -z "$REPO" ]; then CHECK_ERR="В .env не указан UPDATE_REPO (владелец/репозиторий)"; return 1; fi
    if ! body="$(gh "commits/$BRANCH" 2>&1)"; then
        CHECK_ERR="GitHub не ответил: $(printf '%s' "$body" | tail -n 1). Проверьте UPDATE_REPO, UPDATE_BRANCH и UPDATE_GITHUB_TOKEN"
        return 1
    fi
    LATEST="$(printf '%s' "$body" | jq -r '.sha // empty' | tr -dc 0-9a-f | cut -c1-40)"
    LATEST_MSG="$(printf '%s' "$body" | jq -r '.commit.message // ""' | head -n 1)"
    LATEST_DATE="$(printf '%s' "$body" | jq -r '.commit.committer.date // ""')"
    if [ "${#LATEST}" -ne 40 ]; then CHECK_ERR="Не удалось прочитать последний коммит"; return 1; fi
}

# Что нового: коммиты между установленной и последней версией (без слияний), новые — первыми.
# Если установленная версия неизвестна (код ставили вручную) — просто последние коммиты ветки.
# → CHANGES (json-массив, до 30), AHEAD (сколько изменений без слияний впереди, -1 — неизвестно)
fetch_changes() { # текущий последний
    CHANGES='[]'; AHEAD=0
    [ "$1" = "$2" ] && return 0
    pick='[.[] | select((.parents | length) < 2) | {sha: .sha, message: ((.commit.message // "") | split("\n")[0] | .[0:200]),
           date: (.commit.committer.date // ""), author: ((.commit.author.name // "") | .[0:60])}] | .[0:30]'
    if [ -n "$1" ] && body="$(gh "compare/$1...$2" 2>/dev/null)"; then
        AHEAD="$(printf '%s' "$body" | jq -r '[.commits // [] | .[] | select((.parents | length) < 2)] | length' 2>/dev/null | tr -dc 0-9)"
        CHANGES="$(printf '%s' "$body" | jq -c "(.commits // []) | reverse | $pick" 2>/dev/null)" || CHANGES='[]'
    else
        AHEAD=-1
        if body="$(gh "commits?sha=$BRANCH&per_page=15" 2>/dev/null)"; then
            CHANGES="$(printf '%s' "$body" | jq -c "$pick" 2>/dev/null)" || CHANGES='[]'
        fi
    fi
    [ -n "$CHANGES" ] || CHANGES='[]'
    [ -n "$AHEAD" ] || AHEAD=0
}

check() {
    cur="$(current_commit)"
    if fetch_latest; then
        fetch_changes "$cur" "$LATEST"
        put available.json "$(jq -cn --arg at "$(now)" --arg cur "$cur" --arg latest "$LATEST" --arg msg "$(clean "$LATEST_MSG")" \
            --arg date "$LATEST_DATE" --arg branch "$(clean "$BRANCH")" --arg repo "$(clean "$REPO")" \
            --argjson changes "$CHANGES" --argjson ahead "$AHEAD" \
            '{ok: true, checked_at: $at, current: $cur, latest: $latest, message: $msg, date: $date,
              branch: $branch, repo: $repo, ahead: $ahead, changes: $changes}')"
    else
        put available.json "$(printf '{"ok":false,"checked_at":"%s","current":"%s","error":"%s","branch":"%s","repo":"%s"}' \
            "$(now)" "$cur" "$(clean "$CHECK_ERR")" "$(clean "$BRANCH")" "$(clean "$REPO")")"
    fi
}

# Копия базы перед миграциями: нужна, чтобы откат вернул и код, и данные
backup_db() { # файл
    if dc exec -T db pg_dump -U "$DB_USER" -d "$DB_NAME" 2>>"$LOG" | gzip > "$1"; then
        [ -s "$1" ] && { chmod 600 "$1"; log "Копия базы: $(basename "$1")"; return 0; }
    fi
    rm -f "$1"; log "Копия базы не удалась"; return 1
}

restore_db() { # файл
    log "Возвращаем базу из $(basename "$1")…"
    # shellcheck disable=SC2046
    dc stop $(dc config --services 2>>"$LOG" | grep -vx updater | grep -vx db | tr '\n' ' ') >> "$LOG" 2>&1 || true
    dc exec -T db psql -q -U "$DB_USER" -d "$DB_NAME" -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;' >> "$LOG" 2>&1 || return 1
    gunzip -c "$1" | dc exec -T db psql -q -U "$DB_USER" -d "$DB_NAME" >> "$LOG" 2>&1
}

# Код без .env, копий, git и состояния — то, что меняет обновление
SYNC_EXCLUDES="--exclude=/.env --exclude=/.env.* --exclude=/backups --exclude=/.git --exclude=/.deployed-commit --exclude=/media"

sync_code() { # каталог-источник
    # shellcheck disable=SC2086
    rsync -a --delete $SYNC_EXCLUDES "$1/" "$DIR/" >> "$LOG" 2>&1
}

services() { dc config --services 2>>"$LOG" | grep -vx updater | tr '\n' ' '; }

healthy() {
    i=0
    while [ "$i" -lt 30 ]; do    # до 2,5 минут
        sleep 5; i=$((i + 1))
        w="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://web:8000/api/health || echo 000)"
        if [ "$w" = 200 ]; then
            log "Сайт отвечает ($w)"; return 0
        fi
    done
    log "Нет ответа: сайт $w"
    return 1
}

build_and_start() {
    log "Сборка образов…"
    dc build >> "$LOG" 2>&1 || { log "Сборка не удалась"; return 1; }
    log "Миграции и перезапуск…"
    # shellcheck disable=SC2046
    dc up -d --remove-orphans $(services) >> "$LOG" 2>&1 || { log "Запуск не удался (миграции или контейнеры)"; return 1; }
    healthy
}

# После удачного обновления убираем то, что копится от сборки к сборке: кэш сборки Docker
# (оставляем последний 1 ГБ) и старые образы без имени. Работающие образы, база (тома) и ролики не трогаются.
# Ошибка очистки не считается ошибкой обновления.
cleanup_docker() {
    before="$(df -Pm "$DIR" 2>/dev/null | awk 'NR==2{print $4}')"
    # 1 ГБ самого свежего кэша оставляем, чтобы следующая сборка не шла с нуля
    docker builder prune -af --keep-storage 1g >> "$LOG" 2>&1 || docker builder prune -af >> "$LOG" 2>&1 || true
    docker image prune -f >> "$LOG" 2>&1 || true
    after="$(df -Pm "$DIR" 2>/dev/null | awk 'NR==2{print $4}')"
    if [ -n "$before" ] && [ -n "$after" ]; then
        log "Очистка: свободно на диске $((after / 1024)),$(( (after % 1024) * 10 / 1024 )) ГБ (освобождено $(( (after - before) )) МБ)"
    fi
}

update() { # by
    started="$(now)"
    from="$(current_commit)"
    : > "$LOG"; chmod 644 "$LOG"
    log "Обновление запросил: $1"
    status running check "Проверяем последнюю версию" "$from" "" "$started"
    if ! fetch_latest; then status failed check "$CHECK_ERR" "$from" "" "$started"; log "$CHECK_ERR"; return; fi
    to="$LATEST"
    log "Сейчас: ${from:-неизвестно}, последняя: $to — $LATEST_MSG"
    if [ "$from" = "$to" ]; then
        status ok done "Уже установлена последняя версия" "$from" "$to" "$started"; check; return
    fi

    status running backup "Сохраняем копию базы и текущего кода" "$from" "$to" "$started"
    mkdir -p "$BACKUPS"
    ts="$(date -u +%Y%m%d-%H%M%S)"
    dump="$BACKUPS/db-$ts.sql.gz"
    if ! backup_db "$dump"; then
        status failed backup "Копия базы не создана — обновление не начато, сервис работает как раньше" "$from" "$to" "$started"
        return
    fi
    code="$BACKUPS/code-$ts.tar.gz"
    if ! tar -czf "$code" -C "$DIR" --exclude=./backups --exclude=./.env --exclude='./.env.*' --exclude=./.git --exclude=./media . 2>>"$LOG"; then
        rm -f "$code"
        status failed backup "Не удалось сохранить архив текущего кода — обновление не начато" "$from" "$to" "$started"
        return
    fi
    chmod 600 "$code"
    log "Архив текущего кода: $(basename "$code")"
    # храним по 5 последних копий кода и базы
    ls -1t "$BACKUPS"/code-*.tar.gz 2>/dev/null | tail -n +6 | xargs -r rm -f
    ls -1t "$BACKUPS"/db-*.sql.gz 2>/dev/null | tail -n +6 | xargs -r rm -f

    status running download "Скачиваем новую версию" "$from" "$to" "$started"
    rm -rf "$WORK"; mkdir -p "$WORK/new"
    if ! gh "tarball/$to" > "$WORK/new.tgz" 2>>"$LOG" || ! tar -xzf "$WORK/new.tgz" -C "$WORK/new" --strip-components=1 2>>"$LOG" \
        || [ ! -f "$WORK/new/docker-compose.yml" ] || [ ! -f "$WORK/new/Dockerfile" ]; then
        rm -rf "$WORK"
        status failed download "Не удалось скачать новую версию — сервис работает как раньше" "$from" "$to" "$started"
        return
    fi
    printf '%s\n' "$to" > "$WORK/new/.release-commit"

    status running install "Заменяем код, собираем и перезапускаем" "$from" "$to" "$started"
    if sync_code "$WORK/new" && build_and_start; then
        printf '%s\n' "$to" > "$DIR/.deployed-commit"
        rm -rf "$WORK"
        cleanup_docker
        log "Готово"
        status ok done "Обновлено до ${to%"${to#???????}"}" "$from" "$to" "$started"
        check
        restart_self
        return
    fi

    log "Ошибка — возвращаем прежнюю версию из $(basename "$code")"
    status running rollback "Ошибка — возвращаем прежнюю версию" "$from" "$to" "$started"
    rm -rf "$WORK/old"; mkdir -p "$WORK/old"
    if tar -xzf "$code" -C "$WORK/old" 2>>"$LOG" && sync_code "$WORK/old" && restore_db "$dump" && build_and_start; then
        status failed rollback "Новая версия не запустилась — возвращена прежняя, сервис работает. Подробности в журнале" "$from" "$to" "$started"
    else
        status failed rollback "Новая версия не запустилась, и откат не удался. Нужна помощь: смотрите журнал, копия базы и кода — в backups/" "$from" "$to" "$started"
    fi
    rm -rf "$WORK"
}

# Новая версия самого модуля обновления. Этот контейнер не может пересоздать себя сам (его остановят посреди
# команды), поэтому это делает отдельный короткоживущий контейнер из текущего образа.
restart_self() {
    img="$(docker inspect -f '{{.Image}}' "$(hostname)" 2>/dev/null)"
    [ -n "$img" ] || return 0
    docker run -d --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$DIR:$DIR" --entrypoint sh "$img" -c \
        "sleep 5; docker compose --project-directory '$DIR' -f '$DIR/docker-compose.yml' up -d --no-deps updater" >> "$LOG" 2>&1 || true
}

# ------------------------------------------------------------------ основной цикл
if [ ! -f "$STATE/status.json" ] || grep -q '"state":"running"' "$STATE/status.json" 2>/dev/null; then
    status idle "" "" "$(current_commit)" "" ""      # прерванный перезапуском сервер — не «вечно идёт»
fi
last_check=0
while true; do
    put alive.json "$(printf '{"at":"%s","at_ts":%s,"repo":"%s","branch":"%s","token":%s}' \
        "$(now)" "$(date -u +%s)" "$(clean "$REPO")" "$(clean "$BRANCH")" "$([ -n "$TOKEN" ] && echo true || echo false)")"
    if [ -f "$STATE/request.json" ]; then
        action="$(jq -r '.action // ""' "$STATE/request.json" 2>/dev/null)"
        by="$(jq -r '.by // "админка"' "$STATE/request.json" 2>/dev/null | tr -cd '[:alnum:] ._@-' | cut -c1-60)"
        rm -f "$STATE/request.json"
        case "$action" in
            update) update "$by"; last_check="$(date -u +%s)" ;;
            check) check; last_check="$(date -u +%s)" ;;
        esac
    fi
    if [ $(( $(date -u +%s) - last_check )) -ge $((CHECK_EVERY * 60)) ]; then
        check; last_check="$(date -u +%s)"
    fi
    sleep 5
done
