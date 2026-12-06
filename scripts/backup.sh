#!/usr/bin/env bash
# Writes a compressed MongoDB archive. Usage: MONGO_URI=mongodb://... ./scripts/backup.sh [outdir]
# Store backups outside the repository; they contain personal data.
set -euo pipefail
OUT="${1:-backups}/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT"
mongodump --uri "${MONGO_URI:?set MONGO_URI}" --archive="$OUT/vandhan.archive.gz" --gzip
echo "Backup written to $OUT"
