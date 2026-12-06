# Evidence-Grounded AI Interviewer - Docker Image
# Build: docker build -t submission .
# Run: docker run --rm -i --network none -v /data:/data:ro submission

# Base image with CUDA 12.1 for T4 (sm_75)
FROM nvidia/cuda:12.1-runtime-ubuntu22.04 AS base

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.11 \
    python3.11-venv \
    python3.11-dev \
    git \
    curl \
    ca-certificates \
    build-essential \
    cmake \
    && rm -rf /var/lib/apt/lists/*

# Set Python 3.11 as default
RUN update-alternatives --install /usr/bin/python3 python3 /usr/bin/python3.11 1 \
    && update-alternatives --install /usr/bin/python python /usr/bin/python3.11 1

# Create non-root user
RUN groupadd -r interviewer && useradd -r -g interviewer -m -d /home/interviewer -s /bin/bash interviewer

# Set up git safe directory for /data mount
RUN git config --system --add safe.directory '*'

# Build stage for llama.cpp
FROM base AS builder

# Install llama.cpp build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    cmake \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Build llama.cpp with CUDA support for Turing (sm_75)
WORKDIR /opt/llama.cpp
RUN git clone --depth 1 --branch b4479 https://github.com/ggerganov/llama.cpp . \
    && cmake -B build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=75 \
    && cmake --build build --config Release -j$(nproc) \
    && cp build/bin/llama-server /usr/local/bin/ \
    && cp build/lib/libllama.so /usr/local/lib/

# Final stage
FROM base AS final

# Copy llama.cpp runtime
COPY --from=builder /usr/local/bin/llama-server /usr/local/bin/llama-server
COPY --from=builder /usr/local/lib/libllama.so /usr/local/lib/libllama.so

# Set up Python environment
WORKDIR /app
ENV PYTHONHASHSEED=0 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/home/interviewer/.local/bin:${PATH}"

# Create virtual environment
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

# Copy requirements and install
COPY requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir -r /app/requirements.lock

# Download and verify model during build
# Using NVIDIA Nemotron 3 Nano 4B Q4_K_M (GGUF)
ENV MODEL_URL="https://huggingface.co/nvidia/Nemotron-3-Nano-4B-GGUF/resolve/main/Nemotron-3-Nano-4B-Q4_K_M.gguf"
ENV MODEL_SHA256="TODO_FILL_AFTER_DOWNLOAD"
ENV INTERVIEWER_MODEL_PATH="/opt/models/model.gguf"

RUN mkdir -p /opt/models \
    && cd /opt/models \
    && curl -L -o model.gguf "${MODEL_URL}" \
    && echo "${MODEL_SHA256}  model.gguf" | sha256sum -c - \
    && chown -R interviewer:interviewer /opt/models

# Copy application code
COPY --chown=interviewer:interviewer interviewer/ /app/interviewer/
COPY --chown=interviewer:interviewer adapters/ /app/adapters/
COPY --chown=interviewer:interviewer models/MODELS.md /app/models/MODELS.md

# Create scratch directory
RUN mkdir -p /tmp/interviewer && chown interviewer:interviewer /tmp/interviewer

# Switch to non-root user
USER interviewer
WORKDIR /app

# Default entrypoint for stdin/stdout mode
ENTRYPOINT ["python3", "-u", "/app/adapters/stdio_main.py"]