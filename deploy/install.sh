#!/usr/bin/env bash
# Install or update sell-bot on one Ubuntu VPS (trial deployment).
#
#   DOMAIN=bot.example.com PLATFORM_ADMIN_TELEGRAM_IDS=123456789 \
#   PLATFORM_BOT_TOKEN=... bash deploy/install.sh
#
# Idempotent: an existing checkout is fast-forwarded, an existing .env is
# never overwritten. Generated secrets are written only into .env
# (chmod 600) and never printed. Re-running after filling .env values
# continues where the previous run stopped.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/thang1834/sell-bot.git}"
REPO_BRANCH="${REPO_BRANCH:-main}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -z "${INSTALL_DIR:-}" ]; then
  if [ -d "$SCRIPT_DIR/../.git" ]; then
    INSTALL_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
  else
    INSTALL_DIR="/opt/sell-bot"
  fi
fi

log() { printf '[sell-bot] %s\n' "$*"; }
die() { printf '[sell-bot] ERROR: %s\n' "$*" >&2; exit 1; }

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null 2>&1 || die "run as root or install sudo first"
  SUDO="sudo"
fi

# --- prerequisites -----------------------------------------------------
for tool in git openssl curl; do
  command -v "$tool" >/dev/null 2>&1 || die "missing $tool; install it first (apt-get install -y $tool)"
done
if ! command -v docker >/dev/null 2>&1; then
  log "Docker not found; installing via the official get.docker.com script"
  curl -fsSL https://get.docker.com | $SUDO sh
fi
docker compose version >/dev/null 2>&1 \
  || die "docker compose plugin missing; install docker-compose-plugin"
$SUDO docker info >/dev/null 2>&1 || die "docker daemon is not reachable"

compose() {
  $SUDO docker compose --env-file "$INSTALL_DIR/.env" \
    -f "$INSTALL_DIR/deploy/docker-compose.prod.yml" "$@"
}

# --- checkout ----------------------------------------------------------
if [ -d "$INSTALL_DIR/.git" ]; then
  log "updating checkout in $INSTALL_DIR"
  git -C "$INSTALL_DIR" fetch origin "$REPO_BRANCH"
  git -C "$INSTALL_DIR" checkout "$REPO_BRANCH"
  git -C "$INSTALL_DIR" pull --ff-only origin "$REPO_BRANCH"
else
  log "cloning $REPO_URL into $INSTALL_DIR"
  $SUDO mkdir -p "$(dirname "$INSTALL_DIR")"
  $SUDO git clone --branch "$REPO_BRANCH" "$REPO_URL" "$INSTALL_DIR"
  $SUDO chown -R "$(id -un)" "$INSTALL_DIR" 2>/dev/null || true
fi
cd "$INSTALL_DIR"

# --- .env --------------------------------------------------------------
prompt_value() {
  # prompt_value VAR "question" [secret]
  local var="$1" question="$2" secret="${3:-}" value=""
  if [ -n "${!var:-}" ]; then
    return
  fi
  if [ -t 0 ]; then
    if [ "$secret" = "secret" ]; then
      read -r -s -p "$question: " value; echo
    else
      read -r -p "$question: " value
    fi
    printf -v "$var" '%s' "$value"
  fi
}

set_env() {
  # set_env KEY VALUE -- replace or append in .env, value never printed.
  local key="$1" value="$2" tmp
  tmp="$(mktemp)"
  grep -v "^${key}=" .env > "$tmp" || true
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  mv "$tmp" .env
  chmod 600 .env
}

if [ ! -f .env ]; then
  log "creating .env with freshly generated secrets (not printed)"
  prompt_value DOMAIN "Domain pointing at this VPS (e.g. bot.example.com)"
  prompt_value PLATFORM_ADMIN_TELEGRAM_IDS "Platform admin Telegram ID(s), comma-separated"
  prompt_value PLATFORM_BOT_TOKEN "Platform bot token from BotFather" secret
  cp .env.example .env
  chmod 600 .env
  set_env APP_ENV production
  set_env DOMAIN "${DOMAIN:-}"
  set_env DATABASE_URL "postgresql+asyncpg://sell_bot:unused-in-compose@postgres:5432/sell_bot"
  set_env REDIS_URL "redis://redis:6379/0"
  set_env ENCRYPTION_MASTER_KEY "$(openssl rand -base64 32)"
  set_env PLATFORM_BOT_TOKEN "${PLATFORM_BOT_TOKEN:-replace-with-platform-bot-token}"
  set_env TELEGRAM_MODE webhook
  set_env WEBHOOK_BASE_URL "https://${DOMAIN:-example.invalid}"
  set_env WEBHOOK_SECRET "$(openssl rand -hex 32)"
  set_env PLATFORM_ADMIN_TELEGRAM_IDS "${PLATFORM_ADMIN_TELEGRAM_IDS:-100000001}"
  set_env POSTGRES_PASSWORD "$(openssl rand -hex 24)"
  set_env MINI_APP_BASE_URL "https://${DOMAIN:-example.invalid}"
  log ".env created; back up ENCRYPTION_MASTER_KEY separately or encrypted data is unrecoverable"
else
  log ".env already exists; leaving it untouched"
fi

# Refuse to start with placeholder values still in place.
missing=""
grep -q '^DOMAIN=.\+' .env || missing="$missing DOMAIN"
grep -q 'replace-with' .env && missing="$missing PLATFORM_BOT_TOKEN"
grep -q '^PLATFORM_ADMIN_TELEGRAM_IDS=100000001$' .env \
  && missing="$missing PLATFORM_ADMIN_TELEGRAM_IDS"
grep -q 'example\.invalid' .env && missing="$missing DOMAIN/WEBHOOK_BASE_URL"
if [ -n "$missing" ]; then
  die "fill these values in $INSTALL_DIR/.env then re-run:$missing"
fi

# --- database, migration, app ------------------------------------------
log "starting PostgreSQL and Redis"
compose up -d postgres redis
log "building app image and running migrations"
compose build app
compose run --rm app alembic upgrade head
log "starting app and Caddy (HTTPS)"
compose up -d
compose ps

cat <<'NEXT'

[sell-bot] Stack is up. Next steps:
  1. Smoke test:
       docker compose --env-file .env -f deploy/docker-compose.prod.yml \
         exec app python scripts/smoke_test.py
  2. Seed the trial shop (fake catalogue/stock, idempotent):
       docker compose --env-file .env -f deploy/docker-compose.prod.yml \
         exec -e CONFIRM_SEED_TRIAL_SHOP=yes app \
         python scripts/seed_trial_shop.py
  3. Deploy the shop GAS reconciler (gas-reconciler/README.md), then
     onboard the shop bot token + VietQR + GAS endpoint in Telegram.
  4. Buy one low-price item end to end and check delivery + notifications.
  Full checklist: docs/06-operations-customers/deployment.md
NEXT
