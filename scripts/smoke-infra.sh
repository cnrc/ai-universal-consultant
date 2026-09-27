#!/usr/bin/env bash
#
# Smoke-тест инфраструктуры: Docker Compose + Nginx.
#
# Проверяет критерии приёмки:
#   1. nginx -t (конфигурация валидна)
#   2. Healthcheck Nginx (контейнер healthy, /health отвечает)
#   3. Маршруты / (admin), /api (backend), /widget (widget), /settings/widget (admin-виджет) отвечают
#   4. Обновление страниц /widget и /settings/widget без 404
#   5. Статические ресурсы (/widget/_next/...) загружаются
#   6. Авторизация admin через Nginx (login + токен)
#   7. Загрузка и скачивание файлов без прямого доступа к S3-хранилищу
#   8. В ответах API и frontend нет внутренних адресов (rustfs:9000, backend:8000)
#
# Требования: docker compose v2, curl. Стек должен быть поднят
# (скрипт сам выполнит `docker compose up -d postgresql redis backend admin widget rustfs nginx`).
# celery-worker в smoke не участвует (критерии его не используют) и исключён,
# чтобы не создавать лишнюю нагрузку на CI-раннер.
#
# Использование:
#   ./scripts/smoke-infra.sh
#
# Exit code 0 — все проверки прошли, 1 — есть провалы.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -f .env ]; then
    echo "ОШИБКА: файл .env не найден. Создайте его: cp .env.example .env" >&2
    exit 1
fi

# --- Утилиты ---------------------------------------------------------------

env_val() {
    local key="$1" default="${2:-}"
    local v
    v="$(sed -nE "s/^[[:space:]]*${key}[[:space:]]*=[[:space:]]*[\"']?([^\"']*)[\"']?[[:space:]]*$/\1/p" .env | tail -1)"
    echo "${v:-$default}"
}

dc() {
    docker compose "$@"
}

PASS_COUNT=0
FAIL_COUNT=0
FAILED_TESTS=()

ok() {
    PASS_COUNT=$((PASS_COUNT + 1))
    echo "  ✓ $1"
}

fail() {
    FAIL_COUNT=$((FAIL_COUNT + 1))
    FAILED_TESTS+=("$1")
    echo "  ✗ $1"
}

check() {
    local name="$1"
    shift
    if "$@" >/dev/null 2>&1; then
        ok "$name"
    else
        fail "$name"
    fi
}

# wait_for <секунд> <команда...> — ждёт успешного завершения команды
wait_for() {
    local timeout="$1"
    shift
    local waited=0
    while ! "$@" >/dev/null 2>&1; do
        waited=$((waited + 2))
        [ "$waited" -ge "$timeout" ] && return 1
        sleep 2
    done
    return 0
}

http_code() {
    curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$@"
}

# assert_http <имя> <ожидаемый код> <url> [curl-аргументы...]
assert_http() {
    local name="$1" expected="$2" url="$3"
    shift 3
    local code
    code="$(http_code "$url" "$@")"
    if [ "$code" = "$expected" ]; then
        ok "$name"
    else
        fail "$name (HTTP $code, ожидалось $expected)"
    fi
}

# assert_http_retry <имя> <ожидаемый код> <url> <секунд> [curl-аргументы...]
# Первый запрос к dev-серверам Next.js компилирует страницу (30-60 c),
# поэтому для frontend-маршрутов используем ретраи.
assert_http_retry() {
    local name="$1" expected="$2" url="$3" timeout="$4"
    shift 4
    local waited=0 code
    while :; do
        code="$(http_code "$url" "$@")"
        [ "$code" = "$expected" ] && break
        waited=$((waited + 2))
        if [ "$waited" -ge "$timeout" ]; then
            fail "$name (HTTP $code, ожидалось $expected)"
            return 1
        fi
        sleep 2
    done
    ok "$name"
}

# wait_not_502 <имя> <url> <секунд> [curl-аргументы...]
# Ждёт, пока upstream перестанет возвращать 502 (контейнер ещё не готов),
# затем отдельным assert проверяется фактический HTTP-код.
wait_not_502() {
    local name="$1" url="$2" timeout="$3"
    shift 3
    local waited=0 code
    while :; do
        code="$(http_code "$url" "$@")"
        [ "$code" != "502" ] && [ -n "$code" ] && break
        waited=$((waited + 5))
        if [ "$waited" -ge "$timeout" ]; then
            fail "$name (HTTP $code, ожидалось не 502)"
            return 1
        fi
        sleep 5
    done
    ok "$name (перестал отдавать 502)"
}

# request <метод> <url> [curl-аргументы...] → выводит "<код> <тело>"
request_with_body() {
    local method="$1" url="$2"
    shift 2
    local tmp code
    tmp="$(mktemp "${WORKDIR}/resp.XXXXXX")"
    code="$(curl -s -o "$tmp" -w '%{http_code}' --max-time 90 -X "$method" "$url" "$@")"
    echo "${code} $(tr -d '\n' < "$tmp" | cut -c1-500)"
}

WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

UPLOAD_JSON=""
DOWNLOAD_HEADERS=""

NGINX_PORT="$(env_val NGINX_PORT 10000)"
WIDGET_PATH="$(env_val WIDGET_PATH /widget)"
ADMIN_EMAIL="$(env_val ADMIN_EMAIL)"
ADMIN_PASSWORD="$(env_val ADMIN_PASSWORD)"

BASE="http://127.0.0.1:${NGINX_PORT}"

echo "================================================"
echo "  SMOKE-TEST ИНФРАСТРУКТУРЫ (compose + nginx)"
echo "================================================"
echo "Base URL:      ${BASE}"
echo "Admin email:   ${ADMIN_EMAIL}"
echo ""

# --- 1. Конфигурация compose и nginx ---------------------------------------

echo "[1] Конфигурация compose и nginx"

check "docker compose config валиден" dc config --quiet

echo "  → Запуск стека (docker compose up -d)..."
if ! dc up -d postgresql redis backend admin widget rustfs nginx >/dev/null 2>&1; then
    fail "docker compose up -d"
else
    ok "docker compose up -d"
fi

if ! wait_for 180 \
    sh -c '[ "$(docker compose ps --services | wc -l)" -gt 0 ] && \
           [ "$(docker compose ps --services --filter status=running | wc -l)" -eq "$(docker compose ps --services | wc -l)" ]'; then
    fail "контейнеры не поднялись (ожидалось: все сервисы в статусе running)"
    echo ""
    echo "Текущее состояние:"
    dc ps
else
    ok "все сервисы в статусе running"
fi

check "nginx -t (конфигурация nginx валидна)" dc exec -T nginx nginx -t

# --- 2. Healthcheck Nginx ---------------------------------------------------

echo ""
echo "[2] Healthcheck Nginx"

if wait_for 120 \
    sh -c 'docker compose ps | grep "nginx" | grep -q "(healthy)"'; then
    ok "контейнер nginx в статусе healthy"
else
    fail "контейнер nginx не healthy (start_period healthcheck истёк?)"
    echo ""
    echo "Текущее состояние nginx:"
    dc ps nginx
fi

if wait_for 60 curl -sf --max-time 5 "${BASE}/health" >/dev/null; then
    ok "GET /health через Nginx отвечает"
else
    fail "GET /health через Nginx не отвечает"
fi

# --- 3. Маршруты ------------------------------------------------------------

echo ""
echo "[3] Маршруты /, /api, /widget"

# dev-сервер admin может стартовать дольше остальных (много страниц):
# сначала ждём, пока upstream перестанет отдавать 502, затем проверяем 200.
wait_not_502 "GET / → admin (не 502)" "${BASE}/" 420
assert_http_retry "GET / → admin (200, после редиректа на /login)" 200 "${BASE}/" 420 -L
assert_http "GET /api/v1/health → backend (200)" 200 "${BASE}/api/v1/health"
# dev-сервер widget на слабом CI-раннере стартует долго: сначала ждём,
# пока upstream перестанет отдавать 502, затем проверяем фактический код.
wait_not_502 "GET ${WIDGET_PATH} → widget (не 502)" "${BASE}${WIDGET_PATH}" 420
assert_http_retry "GET ${WIDGET_PATH} → widget (200)" 200 "${BASE}${WIDGET_PATH}" 60
# admin-страница управления виджетом живёт под /settings/widget, чтобы не
# пересекаться с публичным маршрутом ${WIDGET_PATH} (standalone-виджет).
assert_http_retry "GET /settings/widget → admin-страница (200)" 200 "${BASE}/settings/widget" 420
SETTINGS_WIDGET_HTML="$(curl -s --max-time 30 "${BASE}/settings/widget")"
if printf '%s' "$SETTINGS_WIDGET_HTML" | grep -qF 'app/(dashboard)/settings/widget/page'; then
    ok "HTML /settings/widget содержит admin-чанк app/(dashboard)/settings/widget/page"
else
    fail "HTML /settings/widget не содержит admin-чанк app/(dashboard)/settings/widget/page"
fi

# --- 4. Обновление страницы /widget без 404 ---------------------------------

echo ""
echo "[4] Обновление /widget (повторный GET без 404)"

assert_http_retry "GET ${WIDGET_PATH} повторно (200, не 404)" 200 "${BASE}${WIDGET_PATH}" 120
assert_http_retry "GET /settings/widget повторно (200, не 404)" 200 "${BASE}/settings/widget" 120

# --- 5. Статические ресурсы /widget -----------------------------------------

echo ""
echo "[5] Статические ресурсы из /widget"

WIDGET_HTML="$(curl -s --max-time 30 "${BASE}${WIDGET_PATH}")"

mapfile -t WIDGET_ASSETS < <(
    printf '%s' "$WIDGET_HTML" |
        grep -oE '(src|href)="[^"]*_next[^"]*"' |
        sed -E 's/^(src|href)="([^"]*)"/\2/' |
        sort -u
)

if [ "${#WIDGET_ASSETS[@]}" -eq 0 ]; then
    fail "в HTML /widget не найдены ресурсы _next"
else
    ok "найдено статических ресурсов: ${#WIDGET_ASSETS[@]}"
    for asset in "${WIDGET_ASSETS[@]}"; do
        if [[ "$asset" == http* ]]; then
            url="$asset"
        elif [[ "$asset" == ${WIDGET_PATH}/* ]]; then
            url="${BASE}${asset}"
        else
            url="${BASE}${WIDGET_PATH}/${asset#/}"
        fi
        assert_http_retry "статический ресурс 200: ${asset}" 200 "$url" 60
    done
fi

# --- 6. Авторизация admin через Nginx ---------------------------------------

echo ""
echo "[6] Авторизация admin через Nginx"

SEED_PY=$(cat <<'PYEOF'
import asyncio, os
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models.phase2 import CustomerAccount, User
from app.core.security import hash_password

EMAIL = os.environ["SMOKE_ADMIN_EMAIL"]
PASSWORD = os.environ["SMOKE_ADMIN_PASSWORD"]

async def run():
    async with SessionLocal() as db:
        res = await db.execute(select(User).where(User.email == EMAIL))
        if res.scalars().first():
            print("admin already exists")
            return
        res = await db.execute(select(CustomerAccount).where(CustomerAccount.name == "Smoke Test Org"))
        customer = res.scalars().first()
        if not customer:
            customer = CustomerAccount(name="Smoke Test Org")
            db.add(customer)
            await db.flush()
        db.add(User(customer_id=customer.id, email=EMAIL, password_hash=hash_password(PASSWORD), role="admin"))
        await db.commit()
        print("admin created")

asyncio.run(run())
PYEOF
)

if dc exec -T \
    -e "SMOKE_ADMIN_EMAIL=${ADMIN_EMAIL}" \
    -e "SMOKE_ADMIN_PASSWORD=${ADMIN_PASSWORD}" \
    backend python -c "$SEED_PY" >/dev/null 2>&1; then
    ok "seed admin-пользователя выполнен"
else
    fail "seed admin-пользователя"
fi

LOGIN_JSON="$(curl -s --max-time 30 -X POST "${BASE}/api/v1/auth/login" \
    -d "username=${ADMIN_EMAIL}&password=${ADMIN_PASSWORD}")"

TOKEN="$(printf '%s' "$LOGIN_JSON" | sed -nE 's/.*"access_token":"([^"]+)".*/\1/p')"

if [ -n "$TOKEN" ]; then
    ok "POST /api/v1/auth/login через Nginx → access_token"
else
    fail "POST /api/v1/auth/login через Nginx (нет токена)"
fi

# --- 7. Загрузка и скачивание файлов (без прямого доступа к S3-хранилищу) ----

echo ""
echo "[7] Загрузка и скачивание файлов через Nginx"

if wait_for 120 \
    sh -c 'docker compose ps | grep "rustfs" | grep -q "(healthy)"'; then
    ok "контейнер rustfs в статусе healthy"
else
    fail "контейнер rustfs не healthy"
fi

UPLOAD_FILE="${WORKDIR}/smoke-test-$(date +%s).pdf"
printf '%%PDF-1.5\nsmoke test document for infra acceptance\n%%%%EOF\n' > "$UPLOAD_FILE"

UPLOAD_RESP="$(request_with_body POST "${BASE}/api/v1/knowledge/documents" \
    -H "Authorization: Bearer ${TOKEN}" \
    -F "file=@${UPLOAD_FILE};type=application/pdf")"
UPLOAD_CODE="$(printf '%s\n' "$UPLOAD_RESP" | awk '{print $1}')"
UPLOAD_JSON="$(printf '%s\n' "$UPLOAD_RESP" | cut -d' ' -f2-)"

DOC_ID="$(printf '%s' "$UPLOAD_JSON" | sed -nE 's/.*"id":"([^"]+)".*/\1/p' | head -1)"

if [ -n "$DOC_ID" ]; then
    ok "POST /api/v1/knowledge/documents через Nginx → загружено ($DOC_ID)"
else
    fail "POST /api/v1/knowledge/documents через Nginx → HTTP ${UPLOAD_CODE:-нет ответа}"
    if [ -n "$UPLOAD_JSON" ]; then
        echo "      Ответ API: $UPLOAD_JSON"
    fi
fi

DOWNLOAD_CODE=""
if [ -n "$DOC_ID" ]; then
    DOWNLOAD_HEADERS="$(curl -s -D - -o "${WORKDIR}/downloaded.pdf" --max-time 60 \
        -H "Authorization: Bearer ${TOKEN}" \
        "${BASE}/api/v1/knowledge/documents/${DOC_ID}/download")"
    DOWNLOAD_CODE="$(printf '%s' "$DOWNLOAD_HEADERS" | head -1 | awk '{print $2}')"

    if [ "$DOWNLOAD_CODE" = "200" ]; then
        ok "GET /{id}/download через Nginx → 200"
    else
        fail "GET /{id}/download через Nginx (HTTP ${DOWNLOAD_CODE:-нет ответа})"
        printf '%s\n' "$DOWNLOAD_HEADERS" | head -5 | sed 's/^/      /'
    fi

    if printf '%s' "$DOWNLOAD_HEADERS" | grep -qi "^Content-Disposition: attachment"; then
        ok "Content-Disposition: attachment присутствует"
    else
        fail "Content-Disposition: attachment отсутствует"
    fi

    if cmp -s "$UPLOAD_FILE" "${WORKDIR}/downloaded.pdf"; then
        ok "Скачанный файл побайтово совпадает с загруженным"
    else
        fail "Скачанный файл отличается от загруженного"
    fi
else
    fail "GET /{id}/download пропущен (нет DOC_ID)"
fi

# --- 8. Анти-утечка внутренних адресов ---------------------------------------

echo ""
echo "[8] В ответах нет внутренних адресов (rustfs:9000, backend:8000)"

RESPONSES="${WORKDIR}/responses.txt"
: > "$RESPONSES"

curl -s --max-time 30 "${BASE}/" >> "$RESPONSES" || true
curl -s --max-time 30 "${BASE}${WIDGET_PATH}" >> "$RESPONSES" || true
curl -s --max-time 30 "${BASE}/settings/widget" >> "$RESPONSES" || true
printf '%s\n' "$LOGIN_JSON" >> "$RESPONSES"
printf '%s\n' "$UPLOAD_JSON" >> "$RESPONSES"
printf '%s\n' "$DOWNLOAD_HEADERS" >> "$RESPONSES"

if grep -qiE 'rustfs:[0-9]+|backend:[0-9]+' "$RESPONSES"; then
    fail "обнаружены внутренние host:port в ответах:"
    grep -oiE 'rustfs:[0-9]+|backend:[0-9]+' "$RESPONSES" | sort -u | sed 's/^/      /'
else
    ok "нет rustfs:* / backend:* в ответах API и frontend"
fi

if grep -qE ':9000|:8000' "$RESPONSES"; then
    fail "обнаружены порты :8000/:9000 в ответах:"
    grep -oE ':9000|:8000' "$RESPONSES" | sort -u | sed 's/^/      /'
else
    ok "нет :8000 / :9000 в ответах API и frontend"
fi

# --- Итог --------------------------------------------------------------------

echo ""
echo "================================================"
echo "  РЕЗУЛЬТАТ: ${PASS_COUNT} ✓ / ${FAIL_COUNT} ✗"
echo "================================================"

if [ "$FAIL_COUNT" -gt 0 ]; then
    echo "Проваленные проверки:"
    for t in "${FAILED_TESTS[@]}"; do
        echo "  - $t"
    done
    echo ""
    echo "Исправьте проблемы и запустите скрипт повторно: ./scripts/smoke-infra.sh"
    exit 1
fi

echo "Все инфраструктурные критерии приёмки выполнены."
exit 0
