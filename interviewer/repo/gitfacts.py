"""Git facts extraction: commit history, authors, blame, etc."""

from __future__ import annotations
import subprocess
import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from pathlib import Path
from interviewer.types import GitFacts


def run_git(repo_path: str, *args: str) -> str:
    """Run git command and return stdout as string."""
    cmd = ["git", "-c", "safe.directory=*", "-C", repo_path] + list(args)
    result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def run_git_bytes(repo_path: str, *args: str) -> bytes:
    """Run git command and return stdout as bytes."""
    cmd = ["git", "-c", "safe.directory=*", "-C", repo_path] + list(args)
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def get_commit_count(repo_path: str) -> int:
    out = run_git(repo_path, "rev-list", "--count", "main")
    return int(out) if out.isdigit() else 0


def get_head_commit(repo_path: str) -> str:
    try:
        return run_git(repo_path, "rev-parse", "main")
    except Exception:
        return ""


def get_authors(repo_path: str) -> Dict[str, Dict[str, Any]]:
    """Get author stats: commit count, line insertions/deletions."""
    # Get all commits with author info
    out = run_git(repo_path, "log", "--pretty=format:%an|%ae|%H", "main")
    authors: Dict[str, Dict[str, Any]] = {}
    
    for line in out.split('\n'):
        if not line:
            continue
        parts = line.split('|', 2)
        if len(parts) != 3:
            continue
        name, email, commit_hash = parts
        key = f"{name} <{email}>"
        
        if key not in authors:
            authors[key] = {"name": name, "email": email, "commits": 0, "insertions": 0, "deletions": 0}
        
        authors[key]["commits"] += 1
        
        # Get numstat for this commit
        try:
            stat_out = run_git(repo_path, "show", "--numstat", "--pretty=format:", commit_hash)
            for stat_line in stat_out.split('\n'):
                if not stat_line.strip():
                    continue
                parts = stat_line.split('\t')
                if len(parts) >= 3:
                    try:
                        ins = int(parts[0]) if parts[0] != '-' else 0
                        dels = int(parts[1]) if parts[1] != '-' else 0
                        authors[key]["insertions"] += ins
                        authors[key]["deletions"] += dels
                    except ValueError:
                        pass
        except RuntimeError:
            pass
    
    return authors


def get_commit_dates(repo_path: str) -> tuple[str, str]:
    """Get first and last commit dates (ISO format)."""
    # First commit (oldest)
    first = run_git(repo_path, "log", "--reverse", "--pretty=format:%cI", "-1", "main")
    # Last commit (newest)
    last = run_git(repo_path, "log", "--pretty=format:%cI", "-1", "main")
    return (first, last)


def get_largest_commit_share(repo_path: str) -> float:
    """Largest single commit's share of total insertions."""
    out = run_git(repo_path, "log", "--pretty=format:%H", "main")
    commits = out.split('\n') if out else []
    
    total_insertions = 0
    max_insertions = 0
    
    for commit in commits:
        if not commit:
            continue
        try:
            stat_out = run_git(repo_path, "show", "--numstat", "--pretty=format:", commit)
            commit_ins = 0
            for stat_line in stat_out.split('\n'):
                if not stat_line.strip():
                    continue
                parts = stat_line.split('\t')
                if len(parts) >= 3:
                    try:
                        ins = int(parts[0]) if parts[0] != '-' else 0
                        commit_ins += ins
                    except ValueError:
                        pass
            total_insertions += commit_ins
            max_insertions = max(max_insertions, commit_ins)
        except RuntimeError:
            pass
    
    if total_insertions == 0:
        return 0.0
    return max_insertions / total_insertions


def get_commit_messages(repo_path: str) -> List[Dict[str, Any]]:
    """Get commit messages with classification."""
    out = run_git(repo_path, "log", "--pretty=format:%H|%s|%b", "main")
    messages = []
    
    for line in out.split('\n'):
        if not line:
            continue
        parts = line.split('|', 2)
        if len(parts) < 2:
            continue
        commit_hash, subject = parts[0], parts[1]
        body = parts[2] if len(parts) > 2 else ""
        
        # Classify commit message
        msg_lower = (subject + " " + body).lower()
        classification = "other"
        if any(kw in msg_lower for kw in ['init', 'initial', 'first commit', 'setup', 'scaffold']):
            classification = "init"
        elif any(kw in msg_lower for kw in ['fix', 'bug', 'patch', 'hotfix', 'resolve']):
            classification = "fix"
        elif any(kw in msg_lower for kw in ['refactor', 'restructure', 'reorganize', 'cleanup', 'clean up']):
            classification = "refactor"
        elif any(kw in msg_lower for kw in ['instead of', 'replace', 'switch', 'migrate', 'change from']):
            classification = "instead_of"
        elif any(kw in msg_lower for kw in ['feat', 'feature', 'add', 'implement', 'create', 'new']):
            classification = "feature"
        elif any(kw in msg_lower for kw in ['doc', 'readme', 'comment', 'changelog']):
            classification = "docs"
        
        messages.append({
            "commit": commit_hash,
            "subject": subject,
            "body": body,
            "classification": classification
        })
    
    return messages


def get_blame_share(repo_path: str, candidate_name: str, candidate_email: str = "") -> Dict[str, float]:
    """Get candidate's blame share per file."""
    # Get all files on main
    files_out = run_git(repo_path, "ls-tree", "-r", "--name-only", "main")
    files = [f for f in files_out.split('\n') if f]
    
    blame_share = {}
    
    for file_path in files:
        try:
            # Get blame for file
            blame_out = run_git(repo_path, "blame", "--line-porcelain", "main", "--", file_path)
            total_lines = 0
            candidate_lines = 0
            
            current_author = ""
            current_email = ""
            
            for blame_line in blame_out.split('\n'):
                if blame_line.startswith('author '):
                    current_author = blame_line[7:]
                elif blame_line.startswith('author-mail '):
                    current_email = blame_line[12:].strip('<>')
                elif blame_line.startswith('\t'):  # Actual source line
                    total_lines += 1
                    if current_author == candidate_name or (candidate_email and current_email == candidate_email):
                        candidate_lines += 1
            
            if total_lines > 0:
                blame_share[file_path] = candidate_lines / total_lines
        except RuntimeError:
            pass
    
    return blame_share


def get_test_counts(repo_path: str) -> Dict[str, int]:
    """Count test files and test functions."""
    files_out = run_git(repo_path, "ls-tree", "-r", "--name-only", "main")
    files = [f for f in files_out.split('\n') if f]
    
    test_files = [f for f in files if is_test_file(f)]
    test_functions = 0
    
    for test_file in test_files:
        try:
            content = run_git(repo_path, "show", f"main:{test_file}")
            test_functions += count_test_functions(content, test_file)
        except RuntimeError:
            pass
    
    return {
        "test_files": len(test_files),
        "test_functions": test_functions,
    }


def is_test_file(path: str) -> bool:
    """Check if a file is a test file based on name/location."""
    path_lower = path.lower()
    return (
        'test' in path_lower.split('/') or
        path_lower.startswith('test_') or
        path_lower.endswith('_test.py') or
        path_lower.endswith('.test.js') or
        path_lower.endswith('.test.ts') or
        path_lower.endswith('spec.js') or
        path_lower.endswith('spec.ts') or
        path_lower.endswith('Test.java') or
        path_lower.endswith('test.cpp') or
        path_lower.endswith('test.cc') or
        path_lower.endswith('test.cxx')
    )


def count_test_functions(content: str, path: str) -> int:
    """Count test functions in a file."""
    count = 0
    if path.endswith('.py'):
        # Python: def test_* or class Test*
        count = len(re.findall(r'^\s*def\s+test_\w+', content, re.MULTILINE))
        count += len(re.findall(r'^\s*class\s+Test\w+', content, re.MULTILINE)) * 5  # Estimate
    elif path.endswith(('.js', '.ts', '.tsx')):
        # JS/TS: test(), it(), describe()
        count = len(re.findall(r'\b(?:test|it|spec)\s*\(', content))
    elif path.endswith('.java'):
        # Java: @Test methods
        count = len(re.findall(r'@Test\s+public\s+void\s+\w+', content))
    elif path.endswith(('.cpp', '.cc', '.cxx', '.c')):
        # C++: TEST() or TEST_F()
        count = len(re.findall(r'\bTEST[_F]?\s*\(', content))
    return count


def get_entrypoints(repo_path: str) -> List[str]:
    """Find entrypoints (main files, scripts, etc.)."""
    files_out = run_git(repo_path, "ls-tree", "-r", "--name-only", "main")
    files = [f for f in files_out.split('\n') if f]
    
    entrypoints = []
    for f in files:
        fname = f.split('/')[-1].lower()
        if fname in ('main.py', '__main__.py', 'main.js', 'index.js', 'main.ts', 'index.ts', 'app.py', 'server.py', 'cli.py', 'main.java', 'main.cpp', 'main.cc', 'main.cxx'):
            entrypoints.append(f)
        elif fname.startswith('main') or fname == 'run.py' or fname == 'start.py':
            entrypoints.append(f)
    
    return entrypoints


def get_readme_claims(repo_path: str) -> List[str]:
    """Extract claims from README."""
    files_out = run_git(repo_path, "ls-tree", "-r", "--name-only", "main")
    files = [f for f in files_out.split('\n') if f]
    
    readme_files = [f for f in files if f.lower().startswith('readme')]
    claims = []
    
    for readme in readme_files:
        try:
            content = run_git(repo_path, "show", f"main:{readme}")
            # Extract bullet points and key sentences
            lines = content.split('\n')
            for line in lines:
                stripped = line.strip()
                if re.match(r'^[-*•\u2022]\s+', stripped):
                    claims.append(stripped[2:].strip())
                elif len(stripped) > 20 and any(kw in stripped.lower() for kw in ['built', 'created', 'implemented', 'features', 'supports', 'handles', 'processes']):
                    claims.append(stripped)
        except RuntimeError:
            pass
    
    return claims


def extract_git_facts(repo_path: str, repo_name: str, candidate_name: str = "", candidate_email: str = "") -> GitFacts:
    """Extract all git facts for a repository."""
    commit_count = get_commit_count(repo_path)
    authors = get_authors(repo_path)
    first_date, last_date = get_commit_dates(repo_path)
    head_commit = get_head_commit(repo_path) or ""
    largest_share = get_largest_commit_share(repo_path)
    commit_messages = get_commit_messages(repo_path)
    blame_share = get_blame_share(repo_path, candidate_name, candidate_email) if candidate_name else {}
    test_counts = get_test_counts(repo_path)
    entrypoints = get_entrypoints(repo_path)
    readme_claims = get_readme_claims(repo_path)
    
    return GitFacts(
        repo_name=repo_name,
        commit_count=commit_count,
        authors=authors,
        first_commit_date=first_date,
        last_commit_date=last_date,
        head_commit=head_commit,
        largest_commit_share=largest_share,
        commit_messages=commit_messages,
        blame_share=blame_share,
        test_counts=test_counts,
        entrypoints=entrypoints,
        readme_claims=readme_claims,
    )