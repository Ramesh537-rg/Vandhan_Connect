#!/usr/bin/env bash
# Restores an archive made by backup.sh. --drop replaces existing collections, so run it on a test database first.
# Usage: MONGO_URI=mongodb://... ./scripts/restore.sh path/to/vandhan.archive.gz
set -euo pipefail
mongorestore --uri "${MONGO_URI:?set MONGO_URI}" --archive="${1:?archive path}" --gzip --drop
echo "Restore finished. Check /api/ready and a few orders before reopening the site."
