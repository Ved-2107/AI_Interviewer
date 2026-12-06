#!/usr/bin/env python3
"""Benchmark LLM models for O1 selection."""

from __future__ import annotations
import json
import time
import statistics
from dataclasses import dataclass
from typing import List, Dict
from interviewer.llm.runtime import LLMRunTime, LLMConfig


@dataclass
class BenchmarkResult:
    model_name: str
    grammar_validity: float  # % valid JSON
    label_accuracy: float    # % correct labels on test set
    p50_latency: float       # seconds
    p95_latency: float       # seconds
    peak_vram_mb: float
    avg_tokens_per_sec: float


TEST_CASES = [
    {
        "question": "What does the main function do?",
        "answer": "The main function initializes the server, loads config, and starts listening on port 8080.",
        "facts": [
            {"fact_id": "init", "text": "Initializes server", "anchors": ["initializes", "server", "starts"]},
            {"fact_id": "config", "text": "Loads configuration", "anchors": ["config", "loads"]},
            {"fact_id": "port", "text": "Listens on port 8080", "anchors": ["port", "8080", "listening"]},
        ],
        "expected_labels": {"init": "present", "config": "present", "port": "present"}
    },
    {
        "question": "How does the cache work?",
        "answer": "It uses an LRU cache with a hash map and doubly linked list for O(1) operations.",
        "facts": [
            {"fact_id": "lru", "text": "Uses LRU eviction", "anchors": ["lru", "eviction"]},
            {"fact_id": "hashmap", "text": "Uses hash map", "anchors": ["hash", "map"]},
            {"fact_id": "dll", "text": "Doubly linked list for O(1)", "anchors": ["linked", "list", "O(1)"]},
        ],
        "expected_labels": {"lru": "present", "hashmap": "present", "dll": "present"}
    },
    {
        "question": "Why did you choose Redis over Memcached?",
        "answer": "We chose Redis because it supports persistence and pub/sub, unlike Memcached.",
        "facts": [
            {"fact_id": "persistence", "text": "Redis has persistence", "anchors": ["persist", "redis"]},
            {"fact_id": "pubsub", "text": "Redis has pub/sub", "anchors": ["pub", "sub", "redis"]},
            {"fact_id": "tradeoff", "text": "Trade-off explained", "anchors": ["tradeoff", "instead", "chose", "because"]},
        ],
        "expected_labels": {"persistence": "present", "pubsub": "present", "tradeoff": "present"}
    },
    {
        "question": "What happens on cache miss?",
        "answer": "On cache miss, it fetches from database and populates the cache.",
        "facts": [
            {"fact_id": "fetch", "text": "Fetches from database", "anchors": ["fetch", "database", "db"]},
            {"fact_id": "populate", "text": "Populates cache", "anchors": ["populate", "cache", "store"]},
        ],
        "expected_labels": {"fetch": "present", "populate": "present"}
    },
    # Paraphrased variants
    {
        "question": "What does the main function do?",
        "answer": "Main func inits server, loads config, listens on 8080.",
        "facts": [
            {"fact_id": "init", "text": "Initializes server", "anchors": ["initializes", "server", "starts"]},
            {"fact_id": "config", "text": "Loads configuration", "anchors": ["config", "loads"]},
            {"fact_id": "port", "text": "Listens on port 8080", "anchors": ["port", "8080", "listening"]},
        ],
        "expected_labels": {"init": "present", "config": "present", "port": "present"}
    },
    {
        "question": "How does the cache work?",
        "answer": "Cache uses LRU with hashmap + doubly linked list for O(1) ops.",
        "facts": [
            {"fact_id": "lru", "text": "Uses LRU eviction", "anchors": ["lru", "eviction"]},
            {"fact_id": "hashmap", "text": "Uses hash map", "anchors": ["hash", "map"]},
            {"fact_id": "dll", "text": "Doubly linked list for O(1)", "anchors": ["linked", "list", "O(1)"]},
        ],
        "expected_labels": {"lru": "present", "hashmap": "present", "dll": "present"}
    },
    # Wrong specifics (should be contradicted or absent)
    {
        "question": "What does the main function do?",
        "answer": "The main function starts a gRPC server on port 9090 with TLS.",
        "facts": [
            {"fact_id": "init", "text": "Initializes server", "anchors": ["initializes", "server", "starts"]},
            {"fact_id": "config", "text": "Loads configuration", "anchors": ["config", "loads"]},
            {"fact_id": "port", "text": "Listens on port 8080", "anchors": ["port", "8080", "listening"]},
        ],
        "expected_labels": {"init": "present", "config": "absent", "port": "contradicted"}
    },
]


def build_prompt(question: str, answer: str, facts: list) -> str:
    import json
    facts_json = json.dumps(facts, separators=(',', ':'))
    return f"""Question: {question}

Candidate's answer: {answer}

Expected facts to check:
{facts_json}

For each fact, output JSON with: fact_id, label (present|partial|absent|contradicted).
Only output valid JSON matching the grammar."""


def evaluate_model(model_path: str, model_name: str) -> BenchmarkResult:
    print(f"\nEvaluating {model_name}...")
    
    config = LLMConfig(
        model_path=model_path,
        n_ctx=4096,
        n_threads=4,
        n_batch=512,
        n_gpu_layers=-1,
        seed=42,
        temperature=0.0,
        top_k=1,
    )
    
    runtime = LLMRunTime(config)
    
    if not runtime.is_ready():
        print(f"  Model failed to load!")
        return BenchmarkResult(model_name, 0, 0, 0, 0, 0, 0)
    
    latencies = []
    grammar_valid = 0
    label_correct = 0
    total_labels = 0
    
    for i, test in enumerate(TEST_CASES):
        prompt = build_prompt(test["question"], test["answer"], test["facts"])
        
        start = time.perf_counter()
        result = runtime.generate_constrained(prompt, "judge_grammar", max_tokens=512)
        elapsed = time.perf_counter() - start
        latencies.append(elapsed)
        
        if result:
            try:
                parsed = json.loads(result)
                grammar_valid += 1
                
                # Check labels
                for judgment in parsed.get("judgments", []):
                    fact_id = judgment.get("fact_id")
                    label = judgment.get("label")
                    expected = test["expected_labels"].get(fact_id)
                    if expected and label == expected:
                        label_correct += 1
                    total_labels += 1
            except json.JSONDecodeError:
                pass  # Invalid JSON
        
        print(f"  Test {i+1}: {elapsed:.2f}s, grammar_ok={result is not None}")
    
    p50 = statistics.median(latencies) if latencies else 0
    p95 = sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0
    
    # Estimate VRAM (would need nvidia-smi sampling during runs)
    peak_vram = 0
    
    result = BenchmarkResult(
        model_name=model_name,
        grammar_validity=grammar_valid / len(TEST_CASES) * 100,
        label_accuracy=label_correct / total_labels * 100 if total_labels else 0,
        p50_latency=p50,
        p95_latency=p95,
        peak_vram_mb=peak_vram,
        avg_tokens_per_sec=0,  # Would need token counting
    )
    
    print(f"  Grammar validity: {result.grammar_validity:.1f}%")
    print(f"  Label accuracy: {result.label_accuracy:.1f}%")
    print(f"  p50 latency: {result.p50_latency:.2f}s")
    print(f"  p95 latency: {result.p95_latency:.2f}s")
    
    return result


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", required=True, help="Model paths to benchmark")
    parser.add_argument("--names", nargs="+", help="Model names (optional)")
    parser.add_argument("--output", help="Output JSON file")
    args = parser.parse_args()
    
    if args.names and len(args.names) != len(args.models):
        print("Error: --names must match --models length")
        return
    
    names = args.names or [f"model_{i}" for i in range(len(args.models))]
    
    results = []
    for model_path, name in zip(args.models, names):
        result = evaluate_model(model_path, name)
        results.append(result)
    
    # Print summary table
    print("\n" + "="*80)
    print(f"{'Model':<30} {'Grammar%':>10} {'Accuracy%':>10} {'p50 (s)':>10} {'p95 (s)':>10} {'VRAM (MB)':>10}")
    print("-"*80)
    for r in results:
        print(f"{r.model_name:<30} {r.grammar_validity:>10.1f} {r.label_accuracy:>10.1f} {r.p50_latency:>10.2f} {r.p95_latency:>10.2f} {r.peak_vram_mb:>10.0f}")
    
    # Save results
    if args.output:
        with open(args.output, 'w') as f:
            json.dump([
                {
                    "model": r.model_name,
                    "grammar_validity": r.grammar_validity,
                    "label_accuracy": r.label_accuracy,
                    "p50_latency": r.p50_latency,
                    "p95_latency": r.p95_latency,
                    "peak_vram_mb": r.peak_vram_mb,
                }
                for r in results
            ], f, indent=2)
        print(f"\nResults saved to {args.output}")


if __name__ == "__main__":
    main()