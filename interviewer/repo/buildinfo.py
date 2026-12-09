"""Build info parser: parses build logs and run output."""

from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Any
from interviewer.types import BuildInfo


@dataclass
class ParsedBuildResult:
    status: str
    build_log: str
    run_output: Optional[str]
    exit_codes: Dict[str, int]
    test_summary: Dict[str, Any]
    key_outputs: List[str]


def parse_build_log(build_log_path: str) -> Dict[str, Any]:
    """Parse build log for key information."""
    try:
        with open(build_log_path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
    except Exception:
        return {"raw": "", "errors": [], "warnings": [], "test_lines": []}
    
    lines = content.split('\n')
    errors = []
    warnings = []
    test_lines = []
    
    for line in lines:
        lower = line.lower()
        if 'error' in lower and not any(skip in lower for skip in ['warning', 'deprecated']):
            errors.append(line.strip())
        elif 'warning' in lower:
            warnings.append(line.strip())
        if any(kw in lower for kw in ['test', 'pass', 'fail', 'ok', 'error']):
            test_lines.append(line.strip())
    
    return {
        "raw": content,
        "errors": errors[-20:],  # Last 20 errors
        "warnings": warnings[-20:],
        "test_lines": test_lines[-50:],
    }


def parse_run_output(run_output_path: Optional[str]) -> Dict[str, Any]:
    """Parse run output for key information."""
    if not run_output_path:
        return {"raw": "", "output_lines": [], "exit_code": None}
    
    try:
        with open(run_output_path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
    except Exception:
        return {"raw": "", "output_lines": [], "exit_code": None}
    
    lines = content.split('\n')
    output_lines = [line.strip() for line in lines if line.strip()]
    
    return {
        "raw": content,
        "output_lines": output_lines[-100:],  # Last 100 lines
        "exit_code": None,  # Provided separately
    }


def extract_test_counts(build_log: str, run_output: Optional[str]) -> Dict[str, int]:
    """Extract test counts from build log and run output."""
    counts = {"passed": 0, "failed": 0, "total": 0}
    
    # Common test output patterns
    patterns = [
        r'(\d+)\s+passed',
        r'(\d+)\s+failed',
        r'(\d+)\s+error',
        r'tests?\s*[=:]\s*(\d+)',
        r'OK\s*\((\d+)\s*test',
        r'FAILED\s*\((\d+)',
        r'(\d+)\s+tests?\s+passed',
        r'(\d+)\s+tests?\s+failed',
    ]
    
    text = build_log + (run_output or "")
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            try:
                num = int(match.group(1))
                if 'pass' in pattern.lower() or 'ok' in pattern.lower():
                    counts["passed"] = max(counts["passed"], num)
                elif 'fail' in pattern.lower() or 'error' in pattern.lower():
                    counts["failed"] = max(counts["failed"], num)
                else:
                    counts["total"] = max(counts["total"], num)
            except (ValueError, IndexError):
                pass
    
    if counts["total"] == 0:
        counts["total"] = counts["passed"] + counts["failed"]
    
    return counts


def extract_key_outputs(build_log: str, run_output: Optional[str], max_lines: int = 20) -> List[str]:
    """Extract key output lines for evidence."""
    text = build_log + "\n" + (run_output or "")
    lines = text.split('\n')
    
    # Prioritize lines with interesting content
    keywords = ['error', 'fail', 'pass', 'test', 'warning', 'deprecated', 'version', 'build', 'compile', 'link', 'success', 'completed', 'finished', 'starting', 'running']
    
    scored = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        score = 0
        lower = stripped.lower()
        for kw in keywords:
            if kw in lower:
                score += 1
        # Prefer lines with numbers/identifiers
        if re.search(r'\d+', stripped):
            score += 0.5
        if re.search(r'\b[A-Za-z_][A-Za-z0-9_]{3,}\b', stripped):
            score += 0.5
        scored.append((score, i, stripped))
    
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [s[2] for s in scored[:max_lines]]


def parse_build_info(build_result: Dict[str, Any]) -> BuildInfo:
    """Parse build result into BuildInfo."""
    repo_name = build_result.get("repo", "")
    status = build_result.get("status", "unknown")
    build_log_path = build_result.get("build_log_path", "")
    run_output_path = build_result.get("run_output_path")
    build_exit_code = build_result.get("build_exit_code", -1)
    run_exit_code = build_result.get("run_exit_code")
    
    build_log_content = ""
    run_output_content = None
    
    # Support both file paths and direct content
    # Direct content takes precedence if provided
    if "build_log" in build_result and build_result["build_log"]:
        build_log_content = build_result["build_log"]
    elif build_log_path:
        try:
            with open(build_log_path, 'r', encoding='utf-8', errors='replace') as f:
                build_log_content = f.read()
        except Exception:
            build_log_content = ""
    
    if "run_output" in build_result and build_result["run_output"] is not None:
        run_output_content = build_result["run_output"]
    elif run_output_path:
        try:
            with open(run_output_path, 'r', encoding='utf-8', errors='replace') as f:
                run_output_content = f.read()
        except Exception:
            run_output_content = None
    
    exit_codes = {"build": build_exit_code}
    if run_exit_code is not None:
        exit_codes["run"] = run_exit_code
    
    return BuildInfo(
        repo_name=repo_name,
        status=status,
        build_log=build_log_content,
        run_output=run_output_content,
        exit_codes=exit_codes,
    )


def get_build_evidence_quotes(build_info: BuildInfo, max_quotes: int = 5) -> List[str]:
    """Get key quotes from build info for evidence."""
    quotes = []
    
    # From build log
    if build_info.build_log:
        build_quotes = extract_key_outputs(build_info.build_log, None, max_quotes)
        quotes.extend(build_quotes)
    
    # From run output
    if build_info.run_output:
        run_quotes = extract_key_outputs("", build_info.run_output, max_quotes)
        quotes.extend(run_quotes)
    
    return quotes[:max_quotes]