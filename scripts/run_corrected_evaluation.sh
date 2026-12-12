#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script with sudo/root." >&2
    echo "Usage: sudo bash scripts/run_corrected_evaluation.sh [OUTPUT.csv]" >&2
    exit 1
fi

for command_name in ip iptables ethtool python3; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        echo "Required command not found: $command_name" >&2
        if [[ "$command_name" == "ethtool" ]]; then
            echo "Install it with: sudo apt install -y ethtool" >&2
        fi
        exit 1
    fi
done

OUTPUT_PATH=${1:-submission/updated-evaluation/results.csv}
if [[ "$OUTPUT_PATH" != /* ]]; then
    OUTPUT_PATH="$PROJECT_DIR/$OUTPUT_PATH"
fi
LOG_DIR="$(dirname "$OUTPUT_PATH")/logs"
if [[ -e "$OUTPUT_PATH" || -e "$LOG_DIR" ]]; then
    echo "Output or log path already exists; refusing to overwrite previous results:" >&2
    echo "  $OUTPUT_PATH" >&2
    echo "  $LOG_DIR" >&2
    echo "Choose a new output path or move the existing files aside first." >&2
    exit 1
fi

echo "Running unit tests..."
python3 -m unittest discover -s tests -v

echo "Creating namespace topology (including the router checksum-offload setting)..."
bash scripts/setup_topology.sh

echo "Running three runs under each of the three conditions..."
python3 experiments/run_experiments.py --output "$OUTPUT_PATH" --runs 3

echo "Validating the corrected CSV..."
python3 - "$OUTPUT_PATH" <<'PY'
import csv
import sys
from collections import Counter

path = sys.argv[1]
with open(path, newline="", encoding="utf-8-sig") as csv_file:
    rows = list(csv.DictReader(csv_file))

if len(rows) != 72:
    raise SystemExit("Expected 72 measurement rows, found %d; preserve the output and inspect it." % len(rows))

counts = Counter((row["condition"], row["status"]) for row in rows)
for key, count in sorted(counts.items()):
    print("%s / %s: %d" % (key[0], key[1], count))

failures = [row for row in rows if row["status"] != "success"]
if failures:
    print("%d measurement(s) did not succeed; the CSV and logs are preserved for review." % len(failures))
    print("These are experiment outcomes, not a runner failure; report them in the analysis.")
PY

echo "Corrected results: $OUTPUT_PATH"
echo "Fresh component logs: $LOG_DIR"
echo "The namespace topology remains available for inspection."
echo "When finished, clean it up with: sudo bash scripts/cleanup_topology.sh"
