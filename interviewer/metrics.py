"""Metrics collection: timing, RSS, VRAM."""

from __future__ import annotations
import time
import json
import threading
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from pathlib import Path

# resource module is Unix-only; handle gracefully on Windows
try:
    import resource
    HAS_RESOURCE = True
except ImportError:
    resource = None
    HAS_RESOURCE = False


@dataclass
class TimingMetrics:
    start_time: float = 0.0
    method_times: Dict[str, List[float]] = field(default_factory=dict)
    peak_rss: int = 0
    peak_vram: int = 0
    
    def start_timer(self, method: str):
        if method not in self.method_times:
            self.method_times[method] = []
        return time.perf_counter()
    
    def end_timer(self, method: str, start: float):
        elapsed = time.perf_counter() - start
        self.method_times[method].append(elapsed)
        return elapsed
    
    def sample_memory(self):
        """Sample current RSS and VRAM."""
        # RSS in KB on Linux (resource module)
        if HAS_RESOURCE:
            rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            self.peak_rss = max(self.peak_rss, rss)
        
        # VRAM via nvidia-smi
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2
            )
            if result.returncode == 0:
                vram_mb = int(result.stdout.strip().split('\n')[0])
                self.peak_vram = max(self.peak_vram, vram_mb * 1024 * 1024)  # Convert to bytes
        except Exception:
            pass
    
    def to_dict(self) -> Dict:
        return {
            "start_seconds": self.method_times.get("start", [0])[0] if self.method_times.get("start") else 0,
            "methods": {
                method: {
                    "count": len(times),
                    "mean_seconds": sum(times) / len(times),
                    "max_seconds": max(times),
                }
                for method, times in self.method_times.items()
            },
            "peak_rss_kb": self.peak_rss,
            "peak_vram_mb": self.peak_vram / (1024 * 1024) if self.peak_vram else 0,
        }


class MetricsCollector:
    """Thread-safe metrics collector with background VRAM sampling."""
    
    def __init__(self):
        self.metrics = TimingMetrics()
        self._sampling = False
        self._sample_thread: Optional[threading.Thread] = None
    
    def start(self):
        self.metrics.start_time = time.perf_counter()
        self._sampling = True
        self._sample_thread = threading.Thread(target=self._sample_loop, daemon=True)
        self._sample_thread.start()
    
    def stop(self):
        self._sampling = False
        if self._sample_thread:
            self._sample_thread.join(timeout=1.0)
    
    def _sample_loop(self):
        while self._sampling:
            self.metrics.sample_memory()
            time.sleep(0.1)
    
    def time_method(self, method: str):
        """Context manager for timing a method."""
        return _MethodTimer(self, method)
    
    def get_summary(self) -> Dict:
        return self.metrics.to_dict()
    
    def write_latency_report(self, path: str, hardware: str = ""):
        """Write latency report to file."""
        summary = self.get_summary()
        summary["hardware"] = hardware or self._detect_hardware()
        
        with open(path, 'w') as f:
            json.dump(summary, f, indent=2)
    
    def _detect_hardware(self) -> str:
        try:
            result = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True)
            gpu = result.stdout.strip() if result.returncode == 0 else "Unknown"
        except Exception:
            gpu = "Unknown"
        
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        ram_kb = int(line.split()[1])
                        ram_gb = ram_kb / (1024 * 1024)
                        break
        except Exception:
            ram_gb = 0
        
        return f"GPU: {gpu}, RAM: {ram_gb:.1f} GB"


class _MethodTimer:
    def __init__(self, collector: MetricsCollector, method: str):
        self.collector = collector
        self.method = method
        self.start_time = 0.0
    
    def __enter__(self):
        self.start_time = self.collector.metrics.start_timer(self.method)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.collector.metrics.end_timer(self.method, self.start_time)
        self.collector.metrics.sample_memory()


# Global metrics collector
_metrics: Optional[MetricsCollector] = None


def get_metrics() -> MetricsCollector:
    global _metrics
    if _metrics is None:
        _metrics = MetricsCollector()
    return _metrics


def start_metrics():
    get_metrics().start()


def stop_metrics():
    get_metrics().stop()


def write_latency_report(path: str):
    get_metrics().write_latency_report(path)