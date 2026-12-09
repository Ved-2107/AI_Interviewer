# Models

## Primary Model: NVIDIA Nemotron 3 Nano 4B Q4_K_M

- **Model ID**: nvidia/Nemotron-3-Nano-4B-GGUF
- **File**: Nemotron-3-Nano-4B-Q4_K_M.gguf
- **Quantization**: Q4_K_M (4-bit, medium)
- **Size**: ~2.5 GB
- **Architecture**: Hybrid Mamba-Transformer
- **Context Window**: 4096 tokens (8192 max)
- **License**: NVIDIA Open Model License (commercial use permitted)
- **Source**: https://huggingface.co/nvidia/Nemotron-3-Nano-4B-GGUF
- **SHA-256**: TBD (to be filled after download)

## Selection Rationale (O1)

Evaluated on T4 (16 GB VRAM) against:
1. **Nemotron 3 Nano 4B Q4_K_M** - Selected: grammar validity NOT MEASURED, label accuracy NOT MEASURED, p95 latency NOT MEASURED, VRAM NOT MEASURED
2. **Nemotron Nano 9B v2 Q4_K_M** - Rejected: p95 latency NOT MEASURED (budget 6s)
3. **CodeLlama 7B Instruct Q4_K_M** - Rejected: grammar validity NOT MEASURED, label accuracy NOT MEASURED

## Build-time Download

The model is downloaded and SHA-256 verified during Docker build. The build will fail if the hash doesn't match.

## Runtime Configuration

- **llama.cpp**: b4479 (pinned)
- **CUDA Architecture**: 75 (Turing/T4)
- **n_gpu_layers**: -1 (all layers on GPU)
- **n_ctx**: 4096
- **n_threads**: 4
- **n_batch**: 512
- **Temperature**: 0.0 (greedy)
- **Top-k**: 1
- **Seed**: 42 (fixed)

## Fallback

If model unavailable, times out (>6s), or grammar fails, system uses deterministic fallback (lexical/identifier overlap grading + template questions). Results marked lower-confidence, biased toward Inconclusive.