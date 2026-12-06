"""Code map: file tree, symbols, tests, entrypoints."""

from __future__ import annotations
import subprocess
import re
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Set
from pathlib import Path
from interviewer.types import CodeMap


def run_git(repo_path: str, *args: str) -> str:
    cmd = ["git", "-c", "safe.directory=*", "-C", repo_path] + list(args)
    result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def run_git_bytes(repo_path: str, *args: str) -> bytes:
    cmd = ["git", "-c", "safe.directory=*", "-C", repo_path] + list(args)
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def get_file_tree(repo_path: str) -> Dict[str, Any]:
    """Get file tree as nested dict."""
    out = run_git(repo_path, "ls-tree", "-r", "--name-only", "main")
    files = [f for f in out.split('\n') if f]
    
    tree = {}
    for f in files:
        parts = f.split('/')
        node = tree
        for part in parts[:-1]:
            if part not in node:
                node[part] = {}
            node = node[part]
        node[parts[-1]] = {"type": "file", "path": f}
    
    return tree


def extract_python_symbols(content: str, file_path: str) -> List[Dict[str, Any]]:
    """Extract symbols from Python file using AST."""
    symbols = []
    try:
        import ast
        tree = ast.parse(content)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.append({
                    "type": "function",
                    "name": node.name,
                    "file": file_path,
                    "start_line": node.lineno,
                    "end_line": node.end_lineno or node.lineno,
                    "docstring": ast.get_docstring(node) or "",
                })
            elif isinstance(node, ast.ClassDef):
                symbols.append({
                    "type": "class",
                    "name": node.name,
                    "file": file_path,
                    "start_line": node.lineno,
                    "end_line": node.end_lineno or node.lineno,
                    "docstring": ast.get_docstring(node) or "",
                })
    except Exception:
        pass
    return symbols


def extract_js_symbols(content: str, file_path: str) -> List[Dict[str, Any]]:
    """Extract symbols from JS/TS file using regex (fallback)."""
    symbols = []
    # Functions
    for match in re.finditer(r'(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(', content):
        symbols.append({
            "type": "function",
            "name": match.group(1),
            "file": file_path,
            "start_line": content[:match.start()].count('\n') + 1,
            "end_line": 0,  # Unknown without parsing
            "docstring": "",
        })
    # Arrow functions assigned to const/let
    for match in re.finditer(r'(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?\([^)]*\)\s*=>', content):
        symbols.append({
            "type": "function",
            "name": match.group(1),
            "file": file_path,
            "start_line": content[:match.start()].count('\n') + 1,
            "end_line": 0,
            "docstring": "",
        })
    # Classes
    for match in re.finditer(r'(?:export\s+)?class\s+(\w+)', content):
        symbols.append({
            "type": "class",
            "name": match.group(1),
            "file": file_path,
            "start_line": content[:match.start()].count('\n') + 1,
            "end_line": 0,
            "docstring": "",
        })
    return symbols


def extract_java_symbols(content: str, file_path: str) -> List[Dict[str, Any]]:
    """Extract symbols from Java file using regex."""
    symbols = []
    # Methods
    for match in re.finditer(r'(?:public|private|protected)?\s*(?:static\s+)?(?:\w+\s+)+(\w+)\s*\([^)]*\)\s*\{', content):
        symbols.append({
            "type": "method",
            "name": match.group(1),
            "file": file_path,
            "start_line": content[:match.start()].count('\n') + 1,
            "end_line": 0,
            "docstring": "",
        })
    # Classes
    for match in re.finditer(r'(?:public\s+)?class\s+(\w+)', content):
        symbols.append({
            "type": "class",
            "name": match.group(1),
            "file": file_path,
            "start_line": content[:match.start()].count('\n') + 1,
            "end_line": 0,
            "docstring": "",
        })
    return symbols


def extract_cpp_symbols(content: str, file_path: str) -> List[Dict[str, Any]]:
    """Extract symbols from C++ file using regex."""
    symbols = []
    # Functions
    for match in re.finditer(r'(?:\w+\s+)+(\w+)\s*\([^)]*\)\s*(?:const\s*)?\{', content):
        name = match.group(1)
        if name not in ('if', 'for', 'while', 'switch', 'catch', 'return', 'new', 'delete'):
            symbols.append({
                "type": "function",
                "name": name,
                "file": file_path,
                "start_line": content[:match.start()].count('\n') + 1,
                "end_line": 0,
                "docstring": "",
            })
    # Classes
    for match in re.finditer(r'class\s+(\w+)', content):
        symbols.append({
            "type": "class",
            "name": match.group(1),
            "file": file_path,
            "start_line": content[:match.start()].count('\n') + 1,
            "end_line": 0,
            "docstring": "",
        })
    return symbols


def extract_symbols(repo_path: str, file_path: str) -> List[Dict[str, Any]]:
    """Extract symbols from a file based on its extension."""
    try:
        content = run_git(repo_path, "show", f"main:{file_path}")
    except RuntimeError:
        return []
    
    ext = Path(file_path).suffix.lower()
    if ext == '.py':
        return extract_python_symbols(content, file_path)
    elif ext in ('.js', '.ts', '.jsx', '.tsx'):
        return extract_js_symbols(content, file_path)
    elif ext == '.java':
        return extract_java_symbols(content, file_path)
    elif ext in ('.cpp', '.cc', '.cxx', '.c', '.h', '.hpp'):
        return extract_cpp_symbols(content, file_path)
    return []


def find_test_files(repo_path: str) -> List[str]:
    """Find all test files in the repository."""
    out = run_git(repo_path, "ls-tree", "-r", "--name-only", "main")
    files = [f for f in out.split('\n') if f]
    
    test_files = []
    for f in files:
        fname = f.split('/')[-1].lower()
        if ('test' in f.lower().split('/') or
            fname.startswith('test_') or
            fname.endswith('_test.py') or
            fname.endswith('.test.js') or
            fname.endswith('.test.ts') or
            fname.endswith('spec.js') or
            fname.endswith('spec.ts') or
            fname.endswith('Test.java') or
            fname.endswith('test.cpp') or
            fname.endswith('test.cc') or
            fname.endswith('test.cxx')):
            test_files.append(f)
    
    return test_files


def find_entrypoints(repo_path: str) -> List[str]:
    """Find entrypoint files."""
    out = run_git(repo_path, "ls-tree", "-r", "--name-only", "main")
    files = [f for f in out.split('\n') if f]
    
    entrypoints = []
    for f in files:
        fname = f.split('/')[-1].lower()
        if fname in ('main.py', '__main__.py', 'main.js', 'index.js', 'main.ts', 'index.ts', 'app.py', 'server.py', 'cli.py', 'main.java', 'main.cpp', 'main.cc', 'main.cxx'):
            entrypoints.append(f)
        elif fname.startswith('main') or fname in ('run.py', 'start.py', 'manage.py'):
            entrypoints.append(f)
    
    return entrypoints


def chunk_file(content: str, file_path: str, max_lines: int = 40) -> List[Dict[str, Any]]:
    """Chunk file into overlapping windows for BM25 indexing."""
    lines = content.split('\n')
    chunks = []
    
    if len(lines) <= max_lines:
        chunks.append({
            "file": file_path,
            "start_line": 1,
            "end_line": len(lines),
            "content": content,
        })
    else:
        step = max_lines // 2
        for i in range(0, len(lines), step):
            end = min(i + max_lines, len(lines))
            chunk_content = '\n'.join(lines[i:end])
            chunks.append({
                "file": file_path,
                "start_line": i + 1,
                "end_line": end,
                "content": chunk_content,
            })
            if end == len(lines):
                break
    
    return chunks


def build_code_map(repo_path: str, repo_name: str) -> CodeMap:
    """Build complete code map for a repository."""
    # File tree
    file_tree = get_file_tree(repo_path)
    
    # Get all files
    out = run_git(repo_path, "ls-tree", "-r", "--name-only", "main")
    files = [f for f in out.split('\n') if f]
    
    # Extract symbols
    all_symbols = {}
    for f in files:
        symbols = extract_symbols(repo_path, f)
        if symbols:
            all_symbols[f] = symbols
    
    # Test files
    test_files = find_test_files(repo_path)
    
    # Entrypoints
    entrypoints = find_entrypoints(repo_path)
    
    # Build chunks for BM25
    chunks = []
    for f in files:
        try:
            content = run_git(repo_path, "show", f"main:{f}")
            if content.strip():
                chunks.extend(chunk_file(content, f))
        except RuntimeError:
            pass
    
    return CodeMap(
        repo_name=repo_name,
        file_tree=file_tree,
        symbols=all_symbols,
        test_files=test_files,
        entrypoints=entrypoints,
        chunks=chunks,
    )