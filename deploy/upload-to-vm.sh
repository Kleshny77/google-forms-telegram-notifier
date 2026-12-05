#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Использование: ./deploy/upload-to-vm.sh user@IP_ВМ [путь_к_ssh_ключу]"
  exit 1
fi

REMOTE="$1"
SSH_KEY="${2:-${SSH_KEY:-$HOME/.ssh/id_ed25519}}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REMOTE_DIR="~/forms-bot"

SSH_OPTS=()
RSYNC_SSH=()
if [ -f "$SSH_KEY" ]; then
  SSH_OPTS=(-i "$SSH_KEY")
  RSYNC_SSH=(-e "ssh -i $SSH_KEY")
fi

ssh "${SSH_OPTS[@]}" "$REMOTE" "mkdir -p $REMOTE_DIR/data"

rsync -av "${RSYNC_SSH[@]}" --exclude '.venv' --exclude '__pycache__' --exclude '.git' \
  --exclude '.env' --exclude 'client_secret.json' --exclude 'token.json' \
  --exclude 'data/' --exclude '*.db' \
  "$ROOT/" "$REMOTE:$REMOTE_DIR/"

scp "${SSH_OPTS[@]}" "$ROOT/.env" "$REMOTE:$REMOTE_DIR/.env"
scp "${SSH_OPTS[@]}" "$ROOT/client_secret.json" "$REMOTE:$REMOTE_DIR/data/client_secret.json"
scp "${SSH_OPTS[@]}" "$ROOT/token.json" "$REMOTE:$REMOTE_DIR/data/token.json"

# Базу копируем только при первом деплое: на ВМ она живёт своей жизнью,
# перезапись локальной копией уничтожила бы данные
if [ -f "$ROOT/bot_data.db" ] && ssh "${SSH_OPTS[@]}" "$REMOTE" "[ ! -f $REMOTE_DIR/data/bot_data.db ]"; then
  scp "${SSH_OPTS[@]}" "$ROOT/bot_data.db" "$REMOTE:$REMOTE_DIR/data/bot_data.db"
else
  echo "bot_data.db на ВМ уже есть — не трогаю"
fi

echo "Готово. Теперь на ВМ:"
if [ -f "$SSH_KEY" ]; then
  echo "  ssh -i $SSH_KEY $REMOTE"
else
  echo "  ssh $REMOTE"
fi
echo "  cd ~/forms-bot && docker compose up -d --build"
