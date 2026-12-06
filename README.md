# Evidence-Grounded AI Interviewer

IICPC Winter AI Hackathon '26 - Track 1 Submission

## Overview

This system screens candidate resumes against their git repositories, conducts evidence-grounded interviews, and produces verdicts with citations. It runs entirely locally with no network access at runtime.

## Quick Start

### Prerequisites

- Docker with NVIDIA Container Toolkit (for GPU)
- Or Python 3.11+ with CUDA 12.1 (for local development)

### Build Docker Image

```bash
docker build -t submission .
```

### Run with Harness (from starter kit directory)

```bash
# Class mode (notebook)
cd /path/to/starter-kit
PYTHONPATH=/path/to/ai-interviewer python3 -m harness run \
  --class /path/to/ai-interviewer/adapters/notebook.py:InterviewerSystem \
  --candidate candidates/candidate_01 \
  --mode copilot

# Docker mode
cd /path/to/starter-kit
python3 -m harness run \
  --docker-image submission \
  --gpus all \
  --candidate candidates/candidate_01 \
  --mode copilot

# Stdin/stdout mode
cd /path/to/starter-kit
PYTHONPATH=/path/to/ai-interviewer python3 -m harness run \
  --cmd "python3 /path/to/ai-interviewer/adapters/stdio_main.py" \
  --candidate candidates/candidate_01 \
  --mode copilot
```

### Run Tests

```bash
# Unit tests
cd /path/to/ai-interviewer
python3 -m pytest tests/unit -v

# Determinism tests
python3 -m pytest tests/determinism -v

# Synthetic candidate tests (after generating)
python3 scripts/make_synth_candidates.py
python3 -m pytest tests/personas -v
```

## Architecture

```
interviewer/
├── core.py           # InterviewerSystem: 7 methods + state machine
├── types.py          # Dataclasses & TypedDicts (harness schemas)
├── evidence.py       # Evidence builders + local validator
├── resume.py         # Resume parsing + PII firewall
├── jd.py             # Job description parsing
├── repo/             # Repository analysis
│   ├── gitfacts.py   # Git history, authors, blame
│   ├── codemap.py    # File tree, symbols, AST
│   ├── index.py      # BM25 + identifier index
│   └── buildinfo.py  # Build log parsing
├── verify.py         # Claim verification
├── plan.py           # 10-question interview plan
├── questions.py      # Question templates + answer keys
├── judge.py          # Answer grading (deterministic + LLM)
├── notes.py          # Live notes store
├── verdict.py        # Levels, verdict policy, heuristics
├── rank.py           # Deterministic ranking
├── trust/            # Injection detection + PII redaction
├── llm/              # llama.cpp runtime + grammars
└── metrics.py        # Timing, RSS, VRAM
```

## Key Design Decisions

- **D1**: Hybrid deterministic-first architecture (LLM only for narrow sub-tasks)
- **D2**: Checklist grading with answer keys (no style/fluency scoring)
- **D3**: Contradictions require code anchors
- **D4**: Asymmetric verdict policy (Inconclusive over Not Author)
- **D5**: Lexical + symbolic retrieval (no embeddings)
- **D7**: Untrusted text in data blocks only, grammar-constrained LLM outputs
- **D8**: PII firewall before any model input
- **D12**: llama.cpp with GBNF grammars, greedy decoding, fixed seed
- **D13**: Deterministic fallback for every LLM call

## Heuristics Registry

All heuristics declared in `report.heuristics` with raw values, thresholds, and sources:

| ID | Signal | Threshold |
|---|---|---|
| H1 | Largest commit share | ≥0.80 & ≤3 commits |
| H2 | Authorship share | <0.30 for "complete" claims |
| H3 | Identity resolution | Handle match or single-author ≥0.5 |
| H4 | Date window | >30 days outside claimed |
| H5 | Test count tolerance | ≤20% relative diff |
| H6 | Coverage pass | ≥0.60 |
| H8 | Vagueness | 0 grounded tokens |
| H9 | Injection hits | ≥1 |
| H10 | AI-only stop | All areas covered or 2 failed attempts |
| H11 | LLM timeout | 6 seconds |

## Output Formats

All methods return JSON matching harness schemas (see `docs/REPORT_FORMAT.md` in starter kit).

## License

Competition submission - see hackathon rules.