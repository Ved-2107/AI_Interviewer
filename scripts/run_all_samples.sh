#!/usr/bin/env bash
# Run all sample candidates and generate latency report

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STARTER_KIT_DIR="${STARTER_KIT_DIR:-$(dirname "$PROJECT_DIR")/iicpc}"

if [[ ! -d "$STARTER_KIT_DIR/harness" ]]; then
    echo "ERROR: STARTER_KIT_DIR not set correctly. Current: $STARTER_KIT_DIR"
    exit 1
fi

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
OUT_DIR="$PROJECT_DIR/runs/benchmark_$TIMESTAMP"
mkdir -p "$OUT_DIR"

echo "Running all samples..."
echo "Project: $PROJECT_DIR"
echo "Kit: $STARTER_KIT_DIR"
echo "Output: $OUT_DIR"

# List all candidates
CANDIDATES=$(python3 -m harness candidates 2>/dev/null | grep -E '^candidate_' | head -6)

for cand in $CANDIDATES; do
    echo "=== Running $cand ==="
    
    # Copilot mode
    python3 -m harness run \
        --class "$PROJECT_DIR/adapters/notebook.py:InterviewerSystem" \
        --candidate "$STARTER_KIT_DIR/candidates/$cand" \
        --mode copilot \
        --script "$STARTER_KIT_DIR/examples/scripts/demo_script.json" \
        --out "$OUT_DIR/${cand}_copilot" \
        2>&1 | tee "$OUT_DIR/${cand}_copilot.log"
    
    # AI-only mode
    python3 -m harness run \
        --class "$PROJECT_DIR/adapters/notebook.py:InterviewerSystem" \
        --candidate "$STARTER_KIT_DIR/candidates/$cand" \
        --mode ai_only \
        --out "$OUT_DIR/${cand}_ai_only" \
        2>&1 | tee "$OUT_DIR/${cand}_ai_only.log"
done

# Generate latency report
echo "Generating latency report..."
python3 << EOF
import json
import os
from pathlib import Path

out_dir = Path("$OUT_DIR")
report = {
    "timestamp": "$TIMESTAMP",
    "hardware": "",
    "candidates": {}
}

for run_dir in out_dir.glob("*_copilot"):
    cand = run_dir.name.replace("_copilot", "")
    latency_file = run_dir / "latency.json"
    if latency_file.exists():
        with open(latency_file) as f:
            report["candidates"][cand] = json.load(f)

# Detect hardware
import subprocess
try:
    result = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True)
    gpu = result.stdout.strip() if result.returncode == 0 else "Unknown"
except:
    gpu = "Unknown"

try:
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemTotal:"):
                ram_kb = int(line.split()[1])
                ram_gb = ram_kb / (1024 * 1024)
                break
except:
    ram_gb = 0

report["hardware"] = f"GPU: {gpu}, RAM: {ram_gb:.1f} GB"

report_path = out_dir / f"latency_report_{TIMESTAMP}.json"
with open(report_path, "w") as f:
    json.dump(report, f, indent=2)

print(f"Latency report written to {report_path}")
EOF

echo "Done! Results in $OUT_DIR"