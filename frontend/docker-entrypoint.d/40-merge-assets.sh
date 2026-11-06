#!/bin/sh
set -eu

STORE=/assets-store
ASSETS=/usr/share/nginx/html/assets

mkdir -p "$STORE" "$ASSETS"

# A client may still hold an older index.html that references hashed files from a
# previous release. Keep those files available instead of showing a blank page
# until its service worker updates.
cp -a "$STORE"/. "$ASSETS"/ 2>/dev/null || true
cp -a "$ASSETS"/. "$STORE"/ 2>/dev/null || true

# Bound disk usage: drop assets that no client should still need after a month.
find "$STORE" -type f -mtime +30 -delete 2>/dev/null || true
find "$STORE" -mindepth 1 -type d -empty -delete 2>/dev/null || true
