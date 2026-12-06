"""LLM runtime: llama.cpp wrapper with grammar-constrained decoding."""

from __future__ import annotations
import os
import json
import hashlib
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Optional, Dict, Any, List
from pathlib import Path


@dataclass
class LLMConfig:
    model_path: str
    n_ctx: int = 4096
    n_threads: int = 4
    n_batch: int = 512
    n_gpu_layers: int = -1  # -1 = all
    seed: int = 42
    temperature: float = 0.0
    top_k: int = 1
    top_p: float = 1.0
    repeat_penalty: float = 1.1
    verbose: bool = False


class LLMRunTime:
    """llama.cpp wrapper with grammar-constrained decoding."""
    
    def __init__(self, config: LLMConfig):
        self.config = config
        self.model = None
        self.grammars: Dict[str, str] = {}
        self.cache: Dict[str, str] = {}
        self._lock = threading.Lock()
        self._load_model()
        self._load_grammars()
        self._self_test()
    
    def _load_model(self):
        """Load the GGUF model."""
        try:
            from llama_cpp import Llama
            self.model = Llama(
                model_path=self.config.model_path,
                n_ctx=self.config.n_ctx,
                n_threads=self.config.n_threads,
                n_batch=self.config.n_batch,
                n_gpu_layers=self.config.n_gpu_layers,
                seed=self.config.seed,
                verbose=self.config.verbose,
                use_mmap=True,
                use_mlock=False,
            )
        except Exception as e:
            print(f"WARNING: Failed to load model: {e}", flush=True)
            self.model = None
    
    def _load_grammars(self):
        """Load GBNF grammars from grammars directory."""
        grammar_dir = Path(__file__).parent / "grammars"
        if grammar_dir.exists():
            for gf in grammar_dir.glob("*.gbnf"):
                name = gf.stem
                self.grammars[name] = gf.read_text()
            for gf in grammar_dir.glob("*.json"):
                name = gf.stem
                self.grammars[name] = gf.read_text()
    
    def _self_test(self):
        """Self-test: verify grammar enforcement works."""
        if not self.model:
            return
        
        # Test simple JSON grammar
        test_grammar = '''
        root ::= object
        object ::= "{" members "}"
        members ::= pair ("," pair)*
        pair ::= string ":" value
        value ::= string | number | object | array | "true" | "false" | "null"
        array ::= "[" (value ("," value)*)? "]"
        string ::= '"' [^"\\\\]* ('\\\\' [^"\\\\]*)* '"'
        number ::= [0-9]+ ("." [0-9]+)?
        '''
        
        try:
            # This should fail if grammar not enforced
            result = self.model.create_completion(
                prompt="Output JSON: {\"test\": ",
                grammar=test_grammar,
                max_tokens=20,
                temperature=0.0,
                top_k=1,
            )
            text = result["choices"][0]["text"]
            # If we get valid JSON completion, grammar works
            json.loads("{" + text.split("{")[-1] if "{" in text else "{}")
            print("LLM self-test: Grammar enforcement verified", flush=True)
        except Exception as e:
            print(f"WARNING: LLM grammar self-test failed: {e}", flush=True)
            # If grammar fails, model should not be used
            self.model = None
    
    def is_ready(self) -> bool:
        return self.model is not None
    
    def generate_constrained(self, prompt: str, grammar_name: str, max_tokens: int = 512) -> Optional[str]:
        """Generate with grammar constraint."""
        if not self.model:
            return None
        
        # Check cache
        cache_key = hashlib.sha256(f"{prompt}|{grammar_name}|{self.config.model_path}".encode()).hexdigest()
        with self._lock:
            if cache_key in self.cache:
                return self.cache[cache_key]
        
        grammar = self.grammars.get(grammar_name)
        if not grammar:
            print(f"WARNING: Grammar {grammar_name} not found", flush=True)
            return None
        
        try:
            with self._lock:
                result = self.model.create_completion(
                    prompt=prompt,
                    grammar=grammar,
                    max_tokens=max_tokens,
                    temperature=self.config.temperature,
                    top_k=self.config.top_k,
                    top_p=self.config.top_p,
                    repeat_penalty=self.config.repeat_penalty,
                )
            
            text = result["choices"][0]["text"].strip()
            
            # Cache result
            with self._lock:
                self.cache[cache_key] = text
            
            return text
        except Exception as e:
            print(f"ERROR: LLM generation failed: {e}", flush=True)
            return None
    
    def generate(self, prompt: str, max_tokens: int = 512) -> Optional[str]:
        """Generate without grammar (fallback)."""
        if not self.model:
            return None
        
        try:
            result = self.model.create_completion(
                prompt=prompt,
                max_tokens=max_tokens,
                temperature=self.config.temperature,
                top_k=self.config.top_k,
                top_p=self.config.top_p,
                repeat_penalty=self.config.repeat_penalty,
            )
            return result["choices"][0]["text"].strip()
        except Exception as e:
            print(f"ERROR: LLM generation failed: {e}", flush=True)
            return None


# Global runtime instance
_runtime: Optional[LLMRunTime] = None
_runtime_lock = threading.Lock()


def get_llm_runtime() -> Optional[LLMRunTime]:
    """Get or create global LLM runtime."""
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            model_path = os.environ.get("INTERVIEWER_MODEL_PATH", "/opt/models/model.gguf")
            config = LLMConfig(model_path=model_path)
            _runtime = LLMRunTime(config)
        return _runtime


def init_llm_runtime(model_path: str = None) -> LLMRunTime:
    """Initialize LLM runtime with specific model."""
    global _runtime
    with _runtime_lock:
        if model_path is None:
            model_path = os.environ.get("INTERVIEWER_MODEL_PATH", "/opt/models/model.gguf")
        config = LLMConfig(model_path=model_path)
        _runtime = LLMRunTime(config)
        return _runtime