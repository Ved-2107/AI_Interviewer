"""BM25 and identifier index for lexical retrieval."""

from __future__ import annotations
import re
import math
from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple, Any
from collections import Counter, defaultdict
from interviewer.repo.codemap import CodeMap


@dataclass
class BM25Index:
    """BM25 index over code chunks."""
    chunks: List[Dict[str, Any]] = field(default_factory=list)
    doc_freq: Dict[str, int] = field(default_factory=dict)
    doc_lens: List[int] = field(default_factory=list)
    avgdl: float = 0.0
    k1: float = 1.5
    b: float = 0.75
    
    def build(self, chunks: List[Dict[str, Any]]) -> None:
        self.chunks = chunks
        self.doc_freq = defaultdict(int)
        self.doc_lens = []
        
        # Tokenize all chunks
        tokenized = []
        for chunk in chunks:
            tokens = self._tokenize(chunk.get("content", ""))
            tokenized.append(tokens)
            self.doc_lens.append(len(tokens))
            # Count document frequency
            unique_tokens = set(tokens)
            for tok in unique_tokens:
                self.doc_freq[tok] += 1
        
        self.avgdl = sum(self.doc_lens) / len(self.doc_lens) if self.doc_lens else 0.0
    
    def _tokenize(self, text: str) -> List[str]:
        # Simple tokenizer: split on non-alphanumeric, keep identifiers
        text = text.lower()
        # Keep camelCase/snake_case as single tokens
        tokens = re.findall(r'[a-zA-Z_][a-zA-Z0-9_]*', text)
        # Also split camelCase
        expanded = []
        for tok in tokens:
            expanded.append(tok)
            # Split camelCase
            parts = re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)', tok)
            if len(parts) > 1:
                expanded.extend(p.lower() for p in parts)
        return [t for t in expanded if len(t) >= 2]
    
    def search(self, query: str, top_k: int = 10) -> List[Tuple[float, Dict[str, Any]]]:
        """Search index, return (score, chunk) tuples."""
        if not self.chunks:
            return []
        
        query_tokens = self._tokenize(query)
        if not query_tokens:
            return []
        
        N = len(self.chunks)
        scores = []
        
        for i, chunk in enumerate(self.chunks):
            tokens = self._tokenize(chunk.get("content", ""))
            tf = Counter(tokens)
            dl = self.doc_lens[i]
            
            score = 0.0
            for qtok in query_tokens:
                if qtok not in tf:
                    continue
                freq = tf[qtok]
                df = self.doc_freq.get(qtok, 0)
                if df == 0:
                    continue
                idf = math.log((N - df + 0.5) / (df + 0.5) + 1)
                numerator = freq * (self.k1 + 1)
                denominator = freq + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
                score += idf * numerator / denominator
            
            if score > 0:
                scores.append((score, chunk))
        
        scores.sort(key=lambda x: x[0], reverse=True)
        return scores[:top_k]


@dataclass
class IdentifierIndex:
    """Index of identifiers (function/class/variable names) to locations."""
    index: Dict[str, List[Dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    
    def build(self, code_map: CodeMap) -> None:
        self.index = defaultdict(list)
        
        # Index symbols
        for file_path, symbols in code_map.symbols.items():
            for sym in symbols:
                name = sym.get("name", "")
                if name and len(name) >= 2:
                    self.index[name.lower()].append({
                        "file": file_path,
                        "start_line": sym.get("start_line", 1),
                        "end_line": sym.get("end_line", 1),
                        "type": sym.get("type", "symbol"),
                        "symbol_name": name,
                    })
        
        # Also index identifiers from chunks
        for chunk in code_map.chunks:
            content = chunk.get("content", "")
            identifiers = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b', content)
            for ident in set(identifiers):
                self.index[ident.lower()].append({
                    "file": chunk["file"],
                    "start_line": chunk["start_line"],
                    "end_line": chunk["end_line"],
                    "type": "identifier",
                    "symbol_name": ident,
                })
    
    def lookup(self, identifier: str) -> List[Dict[str, Any]]:
        """Find all locations of an identifier."""
        return self.index.get(identifier.lower(), [])
    
    def find_related(self, identifiers: List[str], top_k: int = 20) -> List[Dict[str, Any]]:
        """Find chunks containing any of the given identifiers."""
        results = []
        seen = set()
        
        for ident in identifiers:
            for loc in self.lookup(ident):
                key = (loc["file"], loc["start_line"])
                if key not in seen:
                    seen.add(key)
                    results.append(loc)
        
        return results[:top_k]


@dataclass
class RetrievalIndex:
    """Combined retrieval index."""
    bm25: BM25Index = field(default_factory=BM25Index)
    identifiers: IdentifierIndex = field(default_factory=IdentifierIndex)
    code_map: CodeMap = None
    
    def build(self, code_map: CodeMap) -> None:
        self.code_map = code_map
        self.bm25.build(code_map.chunks)
        self.identifiers.build(code_map)
    
    def search(self, query: str, top_k: int = 10) -> List[Dict[str, Any]]:
        """Combined search: BM25 + identifier matches."""
        # Get BM25 results
        bm25_results = self.bm25.search(query, top_k * 2)
        
        # Extract identifiers from query
        query_idents = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b', query)
        ident_results = self.identifiers.find_related(query_idents, top_k)
        
        # Combine and deduplicate
        combined = []
        seen = set()
        
        for score, chunk in bm25_results:
            key = (chunk["file"], chunk["start_line"])
            if key not in seen:
                seen.add(key)
                combined.append({
                    "score": score,
                    "file": chunk["file"],
                    "start_line": chunk["start_line"],
                    "end_line": chunk["end_line"],
                    "content": chunk["content"][:500],
                    "source": "bm25",
                })
        
        for loc in ident_results:
            key = (loc["file"], loc["start_line"])
            if key not in seen:
                seen.add(key)
                combined.append({
                    "score": 1.0,  # High base score for exact identifier matches
                    "file": loc["file"],
                    "start_line": loc["start_line"],
                    "end_line": loc["end_line"],
                    "content": "",
                    "source": "identifier",
                    "identifier": loc.get("symbol_name"),
                })
        
        combined.sort(key=lambda x: x["score"], reverse=True)
        return combined[:top_k]
    
    def get_snippet(self, file: str, start_line: int, end_line: int, context_lines: int = 5) -> str:
        """Get code snippet with context."""
        if not self.code_map:
            return ""
        
        for chunk in self.code_map.chunks:
            if chunk["file"] == file and chunk["start_line"] <= start_line and chunk["end_line"] >= end_line:
                lines = chunk["content"].split('\n')
                rel_start = start_line - chunk["start_line"]
                rel_end = end_line - chunk["start_line"]
                ctx_start = max(0, rel_start - context_lines)
                ctx_end = min(len(lines), rel_end + context_lines + 1)
                return '\n'.join(lines[ctx_start:ctx_end])
        
        return ""


def build_retrieval_index(code_map: CodeMap) -> RetrievalIndex:
    """Factory function to build retrieval index."""
    index = RetrievalIndex()
    index.build(code_map)
    return index