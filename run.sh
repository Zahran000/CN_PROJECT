#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: sudo bash run.sh OUTPUT.csv [RUNS]" >&2
    echo "RUNS defaults to 3; provide an explicit output path to protect existing results." >&2
    exit 2
fi

OUTPUT=$1
RUNS=${2:-3}
if ! [[ "$RUNS" =~ ^[1-9][0-9]*$ ]]; then
    echo "RUNS must be a positive integer." >&2
    exit 2
fi

sudo bash scripts/setup_topology.sh
sudo python3 experiments/run_experiments.py --output "$OUTPUT" --runs "$RUNS"