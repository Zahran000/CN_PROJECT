#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script with sudo/root." >&2
    echo "Usage: sudo bash scripts/run_instructor_demo.sh" >&2
    exit 1
fi

STATE_FILE=/tmp/cn-project-instructor-demo-output-path
rm -f -- "$STATE_FILE"
timestamp="$(date +%Y%m%d-%H%M%S)"
output_path="submission/updated-evaluation/instructor-demo-${timestamp}/results.csv"
log_dir="$(dirname "$output_path")/logs"
while [[ -e "$output_path" || -e "$log_dir" ]]; do
    sleep 1
    timestamp="$(date +%Y%m%d-%H%M%S)"
    output_path="submission/updated-evaluation/instructor-demo-${timestamp}/results.csv"
    log_dir="$(dirname "$output_path")/logs"
done

echo "Running the evaluation; results will be saved to: $output_path"
bash scripts/run_corrected_evaluation.sh "$output_path"

printf '%s\n' "$output_path" > "$STATE_FILE"
echo
echo "Evaluation complete. Next, show the topology and this run's results with:"
echo "sudo bash scripts/show_instructor_demo.sh"
