#!/usr/bin/env bash
set -euo pipefail
DATA_DIR="${1:?Usage: ./setup.sh /path/to/data}"
DB_DIR="db"
SCRIPT_DIR="lobby-watch/scripts"
echo "Checking data directory: $DATA_DIR"
for subdir in congress_press senate house; do
    if [ ! -d "$DATA_DIR/$subdir" ]; then
        echo "  ✗ Missing: $DATA_DIR/$subdir"; exit 1
    else
        echo "  ✓ Found: $DATA_DIR/$subdir"
    fi
done
mkdir -p "$DB_DIR"
echo "Ingesting corpus..."
python3 "$SCRIPT_DIR/ingest.py" --data-dir "$DATA_DIR" --db-dir "$DB_DIR"
echo "Resolving entities..."
python3 "$SCRIPT_DIR/entity_resolve.py" --db-dir "$DB_DIR"
echo "Done! Run: python3 $SCRIPT_DIR/tracker.py --db-dir $DB_DIR status"
