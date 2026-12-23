#!/usr/bin/env bash
set -euo pipefail

DEST_DIR="/var/www/html/reports"
SRC="${1:-}"
NAME="${2:-$(basename "$SRC")}"

if [[ -z "$SRC" || ! -f "$SRC" || -L "$SRC" ]]; then
  echo "usage: publish-report <source.md> [target-name.md]" >&2
  exit 1
fi

if [[ ! "$NAME" =~ ^[A-Za-z0-9._-]+\.md$ || "$NAME" == .* ]]; then
  echo "invalid target filename: $NAME" >&2
  exit 1
fi

if [[ ! -d "$DEST_DIR" ]]; then
  echo "dest dir not found: $DEST_DIR" >&2
  exit 1
fi

TMP="$(mktemp "${DEST_DIR}/.${NAME}.XXXXXX")"
trap 'rm -f "$TMP"' EXIT

install -m 0644 "$SRC" "$TMP"
mv -f "$TMP" "${DEST_DIR}/${NAME}"
trap - EXIT