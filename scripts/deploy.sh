#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 ]]; then
  echo "Usage: $0 <ssh-user@host> <remote-project-dir>" >&2
  exit 2
fi
REMOTE="$1"
REMOTE_DIR="$2"
ssh "$REMOTE" "mkdir -p '$REMOTE_DIR'"
git archive --format=tar HEAD | ssh "$REMOTE" "tar -xf - -C '$REMOTE_DIR'"
ssh "$REMOTE" "cd '$REMOTE_DIR' && docker compose up -d --build"
