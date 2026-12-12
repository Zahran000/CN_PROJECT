#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script with sudo/root." >&2
    echo "Usage: sudo bash scripts/show_instructor_demo.sh" >&2
    exit 1
fi

STATE_FILE=/tmp/cn-project-instructor-demo-output-path
if [[ ! -f "$STATE_FILE" ]]; then
    echo "No instructor demo output path found." >&2
    echo "Run the evaluation first: sudo bash scripts/run_instructor_demo.sh" >&2
    exit 1
fi

IFS= read -r output_path < "$STATE_FILE"
if [[ ! -f "$output_path" ]]; then
    echo "The recorded demo CSV is missing: $output_path" >&2
    echo "Run the evaluation again with: sudo bash scripts/run_instructor_demo.sh" >&2
    exit 1
fi

for namespace in cn-server cn-router1 cn-router2 cn-client20 cn-client30; do
    if ! ip netns list | awk '{print $1}' | grep -Fxq "$namespace"; then
        echo "Expected namespace is not running: $namespace" >&2
        echo "Run the instructor evaluation first." >&2
        exit 1
    fi
done

echo "Namespaces:"
ip netns list
echo
echo "Router 1 routes:"
ip -n cn-router1 route
echo
echo "Router 2 routes:"
ip -n cn-router2 route
echo
echo "Results from: $output_path"
python3 - "$output_path" <<'PY'
import csv
import sys
from collections import Counter

with open(sys.argv[1], newline="", encoding="utf-8-sig") as csv_file:
    rows = list(csv.DictReader(csv_file))

if len(rows) != 72:
    raise SystemExit("Expected 72 measurement rows, found %d" % len(rows))

print("Rows:", len(rows))
print(Counter((row["condition"], row["status"]) for row in rows))
PY

echo
echo "Topology remains running. When finished, clean up with:"
echo "sudo bash scripts/cleanup_topology.sh"
