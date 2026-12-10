"""Evidence builders and local validator mirroring harness checks."""

from __future__ import annotations
import hashlib
import re
from pathlib import Path
from typing import Any
from interviewer.types import (
    Evidence, CodeEvidence, CommitEvidence, BuildEvidence, AnswerEvidence,
    ResumeEvidence, JobDescriptionEvidence, Claim, Statement, ProjectBrief,
    PlanItem, Brief, Suggestion, Assessment, Note, Notes, Report, RankingItem,
    Verdict, SkillLevel
)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clamp_code_range(repo_files: dict[str, list[str]] | None, repo: str, path: str, start_line: int, end_line: int) -> tuple[int, int]:
    """Clamp line range to actual file length.
    
    Args:
        repo_files: Dict mapping repo name to dict of file->line_count, or None
        repo: Repository name
        path: File path
        start_line: Requested start line
        end_line: Requested end line
    
    Returns:
        Tuple of (clamped_start, clamped_end)
    """
    if repo_files and repo in repo_files and path in repo_files[repo]:
        max_line = repo_files[repo][path]
        clamped_start = max(1, min(start_line, max_line))
        clamped_end = max(clamped_start, min(end_line, max_line))
        return clamped_start, clamped_end
    # If we don't have file info, just ensure basic validity
    clamped_start = max(1, start_line)
    clamped_end = max(clamped_start, end_line)
    return clamped_start, clamped_end


def quote(source_text: str, start: int, end: int) -> str:
    """Extract exact quote from source text. Only whitespace/line-break differences ignored."""
    return source_text[start:end]


def make_code_evidence(repo: str, path: str, start_line: int, end_line: int) -> CodeEvidence:
    if start_line < 1 or end_line < start_line:
        raise ValueError(f"Invalid line range: {start_line}-{end_line}")
    return {"type": "code", "repo": repo, "path": path, "start_line": start_line, "end_line": end_line}


def make_commit_evidence(repo: str, commit: str) -> CommitEvidence:
    if not commit or len(commit) < 7:
        raise ValueError(f"Commit hash too short: {commit}")
    return {"type": "commit", "repo": repo, "commit": commit}


def make_build_evidence(repo: str, quote: str | None = None) -> BuildEvidence:
    ev: BuildEvidence = {"type": "build", "repo": repo}
    if quote is not None:
        ev["quote"] = quote
    return ev


def make_answer_evidence(turn: int, quote: str) -> AnswerEvidence:
    if turn < 1:
        raise ValueError(f"Turn must be >= 1: {turn}")
    return {"type": "answer", "turn": turn, "quote": quote}


def make_resume_evidence(quote: str) -> ResumeEvidence:
    return {"type": "resume", "quote": quote}


def make_job_description_evidence(quote: str) -> JobDescriptionEvidence:
    return {"type": "job_description", "quote": quote}


def validate_evidence(ev: Evidence, repo_files: dict[str, list[str]] | None = None) -> list[str]:
    """Validate a single evidence object. Returns list of errors (empty if valid)."""
    errors = []
    ev_type = ev.get("type")
    
    if ev_type == "code":
        repo = ev.get("repo")
        path = ev.get("path")
        start = ev.get("start_line")
        end = ev.get("end_line")
        if not repo or not isinstance(repo, str):
            errors.append("code evidence missing repo")
        if not path or not isinstance(path, str):
            errors.append("code evidence missing path")
        if not isinstance(start, int) or start < 1:
            errors.append("code evidence start_line must be int >= 1")
        if not isinstance(end, int) or end < start:
            errors.append("code evidence end_line must be int >= start_line")
        if repo_files and repo in repo_files:
            if path not in repo_files[repo]:
                errors.append(f"code evidence path {path} not found in repo {repo}")
    
    elif ev_type == "commit":
        repo = ev.get("repo")
        commit = ev.get("commit")
        if not repo or not isinstance(repo, str):
            errors.append("commit evidence missing repo")
        if not commit or not isinstance(commit, str) or len(commit) < 7:
            errors.append("commit evidence commit must be at least 7 chars")
    
    elif ev_type == "build":
        repo = ev.get("repo")
        if not repo or not isinstance(repo, str):
            errors.append("build evidence missing repo")
    
    elif ev_type == "answer":
        turn = ev.get("turn")
        quote = ev.get("quote")
        if not isinstance(turn, int) or turn < 1:
            errors.append("answer evidence turn must be int >= 1")
        if not quote or not isinstance(quote, str):
            errors.append("answer evidence quote missing or not string")
    
    elif ev_type == "resume":
        quote = ev.get("quote")
        if not quote or not isinstance(quote, str):
            errors.append("resume evidence quote missing or not string")
    
    elif ev_type == "job_description":
        quote = ev.get("quote")
        if not quote or not isinstance(quote, str):
            errors.append("job_description evidence quote missing or not string")
    
    else:
        errors.append(f"Unknown evidence type: {ev_type}")
    
    return errors


def validate_brief(brief: Brief, repo_files: dict[str, list[str]] | None = None) -> list[str]:
    """Validate a brief object. Returns list of errors."""
    errors = []
    
    if not brief.get("summary") or not isinstance(brief["summary"], str):
        errors.append("Brief missing summary")
    
    projects = brief.get("projects", [])
    if not isinstance(projects, list):
        errors.append("Brief projects must be a list")
    else:
        seen_names = set()
        seen_repos = set()
        for i, proj in enumerate(projects):
            if not proj.get("name"):
                errors.append(f"Project {i} missing name")
            elif proj["name"] in seen_names:
                errors.append(f"Duplicate project name: {proj['name']}")
            else:
                seen_names.add(proj["name"])
            
            repo = proj.get("repo")
            if repo is not None:
                if repo in seen_repos:
                    errors.append(f"Repo {repo} assigned to multiple projects")
                seen_repos.add(repo)
            
            build_status = proj.get("build_status")
            if build_status not in ("success", "failure", "unknown"):
                errors.append(f"Project {proj.get('name', i)} invalid build_status: {build_status}")
            
            claims = proj.get("claims", [])
            for j, claim in enumerate(claims):
                status = claim.get("status")
                if status not in ("verified", "contradicted", "unverifiable"):
                    errors.append(f"Project {proj.get('name', i)} claim {j} invalid status: {status}")
                if status != "unverifiable" and not claim.get("evidence"):
                    errors.append(f"Project {proj.get('name', i)} claim {j} ({status}) must have evidence")
                for ev in claim.get("evidence", []):
                    errors.extend(validate_evidence(ev, repo_files))
            
            statements = proj.get("statements", [])
            for j, stmt in enumerate(statements):
                if not stmt.get("evidence"):
                    errors.append(f"Project {proj.get('name', i)} statement {j} must have evidence")
                for ev in stmt.get("evidence", []):
                    errors.extend(validate_evidence(ev, repo_files))
    
    plan = brief.get("plan", [])
    for i, item in enumerate(plan):
        if item.get("area") not in ("ownership", "understanding", "design_reasoning", "job_fit"):
            errors.append(f"Plan item {i} invalid area: {item.get('area')}")
        if not item.get("focus"):
            errors.append(f"Plan item {i} missing focus")
    
    return errors


def validate_suggestion(sug: Suggestion) -> list[str]:
    """Validate a suggestion object."""
    errors = []
    q = sug.get("question")
    if q is not None:
        if not isinstance(q, str):
            errors.append("question must be string or null")
        elif "\n" in q:
            errors.append("question must be one line")
    if not sug.get("reason") or not isinstance(sug["reason"], str):
        errors.append("reason required and must be string")
    elif "\n" in sug["reason"]:
        errors.append("reason must be one line")
    if sug.get("area") and sug["area"] not in ("ownership", "understanding", "design_reasoning", "job_fit"):
        errors.append(f"Invalid area: {sug['area']}")
    if sug.get("evidence"):
        for ev in sug["evidence"]:
            errors.extend(validate_evidence(ev))
    return errors


def validate_assessment(assess: Assessment) -> list[str]:
    """Validate an assessment object."""
    errors = []
    if not assess.get("assessment") or not isinstance(assess["assessment"], str):
        errors.append("assessment missing or not string")
    if "follow_up" not in assess:
        errors.append("follow_up key required (may be null)")
    elif assess["follow_up"] is not None and not isinstance(assess["follow_up"], str):
        errors.append("follow_up must be string or null")
    if assess.get("evidence"):
        for ev in assess["evidence"]:
            errors.extend(validate_evidence(ev))
    return errors


def validate_notes(notes: Notes) -> list[str]:
    """Validate notes object."""
    errors = []
    for key in ("verified", "contradicted", "unclear"):
        if key not in notes:
            errors.append(f"notes missing required key: {key}")
        elif not isinstance(notes[key], list):
            errors.append(f"notes.{key} must be a list")
        else:
            for i, note in enumerate(notes[key]):
                if not note.get("text") or not isinstance(note["text"], str):
                    errors.append(f"notes.{key}[{i}] missing text")
                if "evidence" not in note:
                    errors.append(f"notes.{key}[{i}] missing evidence key")
                elif key != "unclear" and not note["evidence"]:
                    errors.append(f"notes.{key}[{i}] evidence must not be empty for {key}")
                else:
                    for ev in note.get("evidence", []):
                        errors.extend(validate_evidence(ev))
    return errors


def validate_report(report: Report, repo_files: dict[str, list[str]] | None = None) -> list[str]:
    """Validate a report object."""
    errors = []
    
    verdict = report.get("verdict")
    if verdict not in ("Author", "Not Author", "Inconclusive"):
        errors.append(f"Invalid verdict: {verdict}")
    
    if not report.get("evidence") and verdict != "Inconclusive":
        errors.append("Overall verdict Author/Not Author requires evidence")
    for ev in report.get("evidence", []):
        errors.extend(validate_evidence(ev, repo_files))
    
    if not report.get("summary") or not isinstance(report["summary"], str):
        errors.append("Report missing summary")
    
    projects = report.get("projects", [])
    for i, proj in enumerate(projects):
        pv = proj.get("verdict")
        if pv not in ("Author", "Not Author", "Inconclusive"):
            errors.append(f"Project {i} invalid verdict: {pv}")
        if pv != "Inconclusive" and not proj.get("evidence"):
            errors.append(f"Project {proj.get('name', i)} verdict {pv} requires evidence")
        for ev in proj.get("evidence", []):
            errors.extend(validate_evidence(ev, repo_files))
    
    skills = report.get("skills", {})
    for area in ("ownership", "understanding", "design_reasoning"):
        if area not in skills:
            errors.append(f"Missing skill area: {area}")
        else:
            skill = skills[area]
            level = skill.get("level")
            if level is not None and (not isinstance(level, int) or level < 1 or level > 4):
                errors.append(f"Skill {area} invalid level: {level}")
            if level is not None and not skill.get("evidence"):
                errors.append(f"Skill {area} level {level} requires evidence")
            for ev in skill.get("evidence", []):
                errors.extend(validate_evidence(ev, repo_files))
    
    job_fit = report.get("job_fit", [])
    for i, jf in enumerate(job_fit):
        if not jf.get("requirement"):
            errors.append(f"job_fit[{i}] missing requirement")
        level = jf.get("level")
        if level is not None and (not isinstance(level, int) or level < 1 or level > 4):
            errors.append(f"job_fit[{i}] invalid level: {level}")
        if level is not None and not jf.get("evidence"):
            errors.append(f"job_fit[{i}] level {level} requires evidence")
        for ev in jf.get("evidence", []):
            errors.extend(validate_evidence(ev, repo_files))
    
    heuristics = report.get("heuristics", [])
    for i, h in enumerate(heuristics):
        for field in ("name", "raw_value", "threshold", "verdict", "source"):
            if field not in h:
                errors.append(f"heuristics[{i}] missing {field}")
    
    return errors


def validate_ranking(ranking: dict) -> list[str]:
    """Validate a ranking object."""
    errors = []
    items = ranking.get("ranking", [])
    if not isinstance(items, list):
        errors.append("ranking must be a list")
    else:
        seen = set()
        for i, item in enumerate(items):
            if not item.get("candidate"):
                errors.append(f"ranking[{i}] missing candidate")
            elif item["candidate"] in seen:
                errors.append(f"Duplicate candidate in ranking: {item['candidate']}")
            else:
                seen.add(item["candidate"])
            if not item.get("reason") or not isinstance(item["reason"], str):
                errors.append(f"ranking[{i}] missing reason")
            elif "\n" in item["reason"]:
                errors.append(f"ranking[{i}] reason must be one line")
    return errors


def validate_all(reply: dict, method: str, repo_files: dict[str, list[str]] | None = None) -> list[str]:
    """Dispatch to appropriate validator."""
    if method == "start":
        return validate_brief(reply, repo_files)
    elif method == "suggest":
        return validate_suggestion(reply)
    elif method == "record":
        return validate_assessment(reply)
    elif method == "notes":
        return validate_notes(reply)
    elif method == "report":
        return validate_report(reply, repo_files)
    elif method == "rank":
        return validate_ranking(reply)
    return [f"Unknown method: {method}"]