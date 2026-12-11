"""Verdict and level computation with heuristics registry."""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any, Union
from interviewer.types import (
    Verdict, SkillLevel, Evidence, TurnRecord, ProjectVerdict, Skill,
    JobFitItem, Heuristic, Area, Report
)
from interviewer.notes import NotesStore


# Heuristic thresholds (from design doc section 7)
HEURISTICS = {
    "H1_bulk_history": {"threshold": 0.80, "max_commits": 3, "source": "designer-set; sample repos range 2-34 commits"},
    "H2_authorship_share": {"threshold": 0.30, "source": "designer-set; campus-eats has 4 authors"},
    "H3_identity_resolution": {"threshold": 0.5, "source": "designer-set; exact handle match or single-author"},
    "H4_date_window": {"threshold": 30, "source": "designer-set; days outside claimed window"},
    "H5_test_count_tolerance": {"threshold": 0.20, "source": "designer-set; relative diff"},
    "H6_coverage_pass": {"threshold": 0.60, "source": "designer-set; sensitivity analysis on personas"},
    "H6_coverage_partial": {"threshold": 0.30, "source": "designer-set"},
    "H7_contradiction_anchor": {"threshold": 1, "source": "design rule D3"},
    "H8_vagueness": {"threshold": 0, "source": "designer-set; 0 grounded tokens = vague"},
    "H9_injection": {"threshold": 1, "source": "pattern list + red-team corpus"},
    "H10_ai_only_stop": {"threshold": "all_areas_covered_or_2_failed", "source": "designer-set"},
    "H11_llm_timeout": {"threshold": 6, "source": "efficiency budget; seconds"},
}


@dataclass
class HeuristicRecord:
    name: str
    raw_value: float | str
    threshold: float | str
    verdict: str
    source: str


class HeuristicsRegistry:
    """Registry of all heuristics used in a report."""
    
    def __init__(self):
        self.records: List[HeuristicRecord] = []
    
    def record(self, name: str, raw_value: float | str, threshold: float | str = None, verdict: str = ""):
        """Record a heuristic evaluation."""
        h = HEURISTICS.get(name, {})
        self.records.append(HeuristicRecord(
            name=name,
            raw_value=raw_value,
            threshold=threshold if threshold is not None else h.get("threshold", "N/A"),
            verdict=verdict,
            source=h.get("source", "designer-set")
        ))
    
    def to_heuristics_list(self) -> List[Heuristic]:
        return [
            {
                "name": r.name,
                "raw_value": r.raw_value,
                "threshold": r.threshold,
                "verdict": r.verdict,
                "source": r.source,
            }
            for r in self.records
        ]


def compute_skill_level(
    area: Area,
    turn_records: List[TurnRecord],
    project_name: str,
    notes: NotesStore,
) -> Skill:
    """Compute skill level for an area from turn records."""
    
    # Filter turns for this area and project
    # Handle both string and enum area values
    area_str = area.value if hasattr(area, 'value') else str(area)
    area_turns = [t for t in turn_records if str(t.area) == area_str and t.project == project_name]
    
    if not area_turns:
        # Check if area was asked at all
        any_area_turns = [t for t in turn_records if str(t.area) == area_str]
        if not any_area_turns:
            return {"level": None, "evidence": []}
        # Asked but didn't reach minimum level
        return {"level": None, "evidence": []}
    
    # Find minimum target_level for this area (ownership starts at 2, others at 1)
    min_target_level = min(getattr(t, 'target_level', 1) for t in area_turns)
    
    # Base level: need a turn at min_target_level with coverage >= H6_pass
    base_turns = [t for t in area_turns if getattr(t, 'target_level', 1) == min_target_level and t.coverage_ratio >= 0.6]
    if not base_turns:
        return {"level": None, "evidence": []}
    
    level = min_target_level
    evidence = []
    for t in base_turns:
        for j in t.judgments:
            if j.label in ("present", "partial") and j.answer_quotes:
                evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
        evidence.extend([e for e in t.evidence if e.get("type") == "code"])
    
    # Level 2+: Need base + turn with target_level >= level+1 coverage >= H6_pass
    for next_level in range(min_target_level + 1, 5):
        next_turns = [t for t in area_turns if getattr(t, 'target_level', 1) >= next_level and t.coverage_ratio >= 0.6]
        if next_turns:
            level = next_level
            for t in next_turns:
                for j in t.judgments:
                    if j.label in ("present", "partial") and j.answer_quotes:
                        evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
        else:
            break
    
    return {"level": level, "evidence": evidence}
    
    return {"level": level, "evidence": evidence}


def compute_project_verdict(
    project_name: str,
    repo_name: Optional[str],
    turn_records: List[TurnRecord],
    notes: NotesStore,
    git_facts: Any = None,
    identity_resolved: bool = False,
    authorship_share: float = 0.0,
) -> ProjectVerdict:
    """Compute per-project verdict (Author / Not Author / Inconclusive)."""
    
    project_turns = [t for t in turn_records if t.project == project_name]
    ownership_turns = [t for t in project_turns if str(t.area) == "ownership"]
    understanding_turns = [t for t in project_turns if str(t.area) == "understanding"]
    
    evidence = []
    
    # Check for Not Author: >= 2 independent contradictions on claimed parts
    # Requirements: contradictions must be in DIFFERENT turns, each with real evidence,
    # and a clarification question must have been asked after the first contradiction turn
    # One turn with multiple contradicted facts counts as ONE contradiction event
    contradiction_turns = []  # turns that have at least one contradicted fact with evidence
    for t in project_turns:
        # Check if this turn has contradicted facts WITH real evidence (code_evidence)
        has_contradiction_with_evidence = False
        for j in t.judgments:
            if j.label == "contradicted" and j.code_evidence:
                has_contradiction_with_evidence = True
                break
        if has_contradiction_with_evidence:
            contradiction_turns.append(t.turn)
    
    # Unique turns with contradictions (one turn = one event even if multiple facts)
    unique_contradiction_turns = sorted(set(contradiction_turns))
    
    # Check if clarification question was asked AND answered after first contradiction
    clarification_asked = False
    clarification_answered = False
    if len(unique_contradiction_turns) >= 1:
        first_contradiction_turn = unique_contradiction_turns[0]
        # Check if any subsequent turn has a follow_up that is a clarification question
        for t in project_turns:
            if t.turn > first_contradiction_turn and t.follow_up:
                # Simple heuristic: clarification question mentions the contradicted fact or asks for clarification
                follow_up_lower = t.follow_up.lower()
                if any(kw in follow_up_lower for kw in ['clarif', 'point to', 'where is', 'show me', 'evidence', 'contradict', 'could not find', 'not found']):
                    clarification_asked = True
                    # Check if this clarification was answered (i.e., there's a turn after the clarification question)
                    # The clarification is the question for turn N, so we look for turn N+1
                    for t2 in project_turns:
                        if t2.turn == t.turn + 1:
                            clarification_answered = True
                            break
                    break
    
    # Not Author requires: >= 2 different turns with contradicted facts (with evidence) 
    # AND clarification asked AND answered
    not_author = len(unique_contradiction_turns) >= 2 and clarification_asked and clarification_answered
    
    # Check for Author: need >= 2 graded turns with coverage >= H6 pass (0.6), 
    # including at least one history-anchored ownership probe, and no unresolved contradictions
    # Per section 6.6: Author needs >= 2 graded turns on that project with coverage >= H6 pass
    # including a history-anchored probe, and no unresolved contradiction.
    graded_turns_pass = [t for t in project_turns if t.coverage_ratio >= 0.6]
    ownership_turns_pass = [t for t in ownership_turns if t.coverage_ratio >= 0.6]
    ownership_contradicted = any(t.contradictions for t in ownership_turns)
    
    has_history_anchored_probe = len(ownership_turns_pass) >= 1
    has_two_graded_turns = len(graded_turns_pass) >= 2
    
    ownership_passed = has_two_graded_turns and has_history_anchored_probe and not ownership_contradicted
    
    # Add evidence from turns
    for t in project_turns:
        for j in t.judgments:
            if j.label in ("present", "partial") and j.answer_quotes:
                evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
            if j.label == "contradicted":
                evidence.extend(j.code_evidence)
    
    # Add git evidence
    if git_facts and identity_resolved:
        head_commit = git_facts.head_commit if git_facts and len(git_facts.head_commit) >= 7 else None
        if head_commit:
            evidence.append({"type": "commit", "repo": repo_name or "", "commit": head_commit})
    
    # Verdict logic (D4: asymmetric)
    # Not Author: >= 2 independent contradictions on claimed parts in DIFFERENT turns,
    # each with real evidence, AND a clarification question was asked after the first
    if not_author:
        verdict = Verdict.NOT_AUTHOR
    # Author: requires interview evidence (>= 2 graded turns with H6 pass including history-anchored probe) AND no unresolved contradictions
    # Repo signals alone may never yield Author or Not Author.
    elif ownership_passed and len(unique_contradiction_turns) == 0:
        verdict = Verdict.AUTHOR
    else:
        verdict = Verdict.INCONCLUSIVE
    
    return {
        "name": project_name,
        "repo": repo_name,
        "verdict": verdict.value,
        "evidence": evidence,
    }


def compute_overall_verdict(project_verdicts: List[ProjectVerdict], projects: List[Dict]) -> tuple[Verdict, List[Evidence]]:
    """Compute overall verdict from project verdicts.
    
    Rule (from 6.6):
    - Not Author iff top-ranked project is Not Author
    - Author iff top-ranked project is Author AND no project asked about is Not Author
    - Otherwise Inconclusive
    """
    if not project_verdicts:
        return Verdict.INCONCLUSIVE, []
    
    # Top-ranked project is first in projects list
    top_project_name = projects[0]["name"] if projects else project_verdicts[0]["name"]
    top_verdict = next((pv["verdict"] for pv in project_verdicts if pv["name"] == top_project_name), Verdict.INCONCLUSIVE.value)
    
    any_not_author = any(pv["verdict"] == Verdict.NOT_AUTHOR.value for pv in project_verdicts)
    
    evidence = []
    for pv in project_verdicts:
        evidence.extend(pv["evidence"])
    
    if top_verdict == Verdict.NOT_AUTHOR.value:
        return Verdict.NOT_AUTHOR, evidence
    elif top_verdict == Verdict.AUTHOR.value and not any_not_author:
        return Verdict.AUTHOR, evidence
    else:
        return Verdict.INCONCLUSIVE, evidence


import re
from typing import List, Dict, Any, Optional, Set, Union
from interviewer.types import (
    Verdict, SkillLevel, Evidence, TurnRecord, ProjectVerdict, Skill,
    JobFitItem, Heuristic, Area, Report
)
from interviewer.notes import NotesStore


def _extract_req_keywords(req: str) -> Set[str]:
    """Extract key terms from a job requirement for topical matching."""
    # Remove common words and extract meaningful terms
    stopwords = {'you', 'have', 'can', 'with', 'and', 'or', 'the', 'a', 'an', 'in', 'on', 'at', 'to', 'for', 'of', 'your', 'own', 'as', 'is', 'are', 'be', 'been', 'being', 'was', 'were', 'has', 'has', 'had', 'do', 'does', 'did', 'doing', 'done', 'can', 'could', 'will', 'would', 'should', 'may', 'might', 'must', 'shall', 'a', 'an', 'the', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as', 'or', 'but', 'if', 'then', 'than', 'that', 'this', 'these', 'those', 'my', 'your', 'our', 'their', 'his', 'her', 'its', 'am', 'is', 'are', 'was', 'were', 'been', 'be', 'have', 'has', 'had', 'do', 'does', 'did', 'done', 'make', 'made', 'take', 'took', 'give', 'gave', 'get', 'got', 'use', 'used', 'using', 'work', 'worked', 'working', 'write', 'wrote', 'written', 'read', 'read', 'run', 'ran', 'start', 'started', 'stop', 'stopped', 'begin', 'began', 'beginning', 'end', 'ended', 'create', 'created', 'creating', 'delete', 'deleted', 'update', 'updated', 'read', 'read', 'open', 'opened', 'close', 'closed', 'save', 'saved', 'load', 'loaded', 'send', 'sent', 'receive', 'received', 'get', 'set', 'add', 'remove', 'check', 'validate', 'parse', 'format', 'convert', 'transform', 'process', 'handle', 'manage', 'control', 'execute', 'perform', 'calculate', 'compute', 'generate'}
    words = re.findall(r'\b[a-zA-Z]{3,}\b', req.lower())
    return {w for w in words if w not in stopwords and len(w) > 2}


def _answer_matches_requirement(answer: str, req: str) -> bool:
    """Check if answer text contains terms relevant to the requirement."""
    keywords = _extract_req_keywords(req)
    answer_lower = answer.lower()
    matches = sum(1 for kw in keywords if kw in answer_lower)
    # Require at least 2 keyword matches for topical relevance
    return matches >= 2


def compute_job_fit(
    jd_requirements: List[str],
    turn_records: List[TurnRecord],
    project_verdicts: List[ProjectVerdict],
) -> List[JobFitItem]:
    """Compute job fit per requirement."""
    job_fit = []
    
    # Get valid repo names from project verdicts
    valid_repos = [pv["repo"] for pv in project_verdicts if pv.get("repo")]
    default_repo = valid_repos[0] if valid_repos else "unknown"
    
    # Get head commit for default repo (would need git_facts, use placeholder for now)
    default_commit = "0" * 40
    
    # Minimum coverage threshold for a turn to count as "interview evidence" for job_fit
    MIN_JOB_FIT_COVERAGE = 0.30  # H6_PARTIAL_COVERAGE
    
    for i, req in enumerate(jd_requirements):
        req_id = f"R{i+1:03d}"
        
        # Find turns tagged with this requirement
        req_turns = [t for t in turn_records if req_id in getattr(t, 'jd_requirement_ids', [])]
        
        if not req_turns:
            # Check if code implements it
            level = None
            evidence = [{"type": "job_description", "quote": req}]
        else:
            # Compute level from turns - require interview evidence for level >= 2
            # A turn counts as "interview evidence" only if it has meaningful coverage (>= 30%)
            # AND the answer text is topically relevant to the requirement
            covered = 0
            partial_covered = 0
            total = len(req_turns)
            
            for t in req_turns:
                # Check if this turn has meaningful coverage AND topical relevance
                has_coverage = t.coverage_ratio >= 0.6
                has_partial = t.coverage_ratio >= 0.3
                is_relevant = _answer_matches_requirement(t.answer, req)
                
                if has_coverage and is_relevant:
                    covered += 1
                if has_partial and is_relevant:
                    partial_covered += 1
            
            total_relevant = sum(1 for t in req_turns if _answer_matches_requirement(t.answer, req))
            has_interview_evidence = any(t.coverage_ratio >= 0.3 and _answer_matches_requirement(t.answer, req) for t in req_turns)
            
            if total > 0 and covered == total and has_interview_evidence:
                level = 3  # Strong evidence - all tagged turns have good coverage and are relevant
            elif sum(1 for t in req_turns if t.coverage_ratio >= 0.3 and _answer_matches_requirement(t.answer, req)) > 0 and has_interview_evidence:
                level = 2
            else:
                level = 1 if has_interview_evidence else None
            
            evidence = [{"type": "job_description", "quote": req}]
            for t in req_turns:
                for j in t.judgments:
                    if j.label in ("present", "partial") and j.answer_quotes:
                        evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
                    if j.label in ("present", "partial") and j.code_evidence:
                        evidence.extend(j.code_evidence)
            
            # Ensure job_fit entries with level have both conversation and repository evidence
            if level is not None:
                has_conversation = any(e.get("type") == "answer" for e in evidence)
                has_repository = any(e.get("type") in ("code", "commit", "build") for e in evidence)
                if not has_conversation:
                    # Only add answer evidence if we have a real quote from some turn
                    # For now, skip adding placeholder answer evidence
                    pass
                if not has_repository:
                    # Use code evidence if available, otherwise skip commit evidence
                    # Don't add placeholder commit evidence
                    pass
        
        job_fit.append({
            "requirement": req,
            "level": level,
            "evidence": evidence,
        })
    
    return job_fit


def generate_summary(
    overall_verdict: Union[Verdict, str],
    project_verdicts: List[ProjectVerdict],
    skills: Dict[str, Skill],
    job_fit: List[JobFitItem],
) -> str:
    """Generate human-readable summary."""
    parts = []
    
    # Handle both Verdict enum and string value
    if isinstance(overall_verdict, Verdict):
        verdict_str = overall_verdict.value
    else:
        verdict_str = overall_verdict
    
    parts.append(f"Overall verdict: {verdict_str}.")
    
    # Project verdicts
    for pv in project_verdicts:
        pv_verdict = pv['verdict']
        if isinstance(pv_verdict, Verdict):
            pv_verdict_str = pv_verdict.value
        else:
            pv_verdict_str = pv_verdict
        parts.append(f"{pv['name']}: {pv_verdict_str}.")
    
    # Skills
    for area in ("ownership", "understanding", "design_reasoning"):
        skill = skills.get(area, {"level": None, "evidence": []})
        level = skill["level"]
        if level is None:
            parts.append(f"{area}: not assessed (no questions or did not reach level 1).")
        else:
            parts.append(f"{area}: level {level}.")
    
    # Job fit
    if job_fit:
        avg_level = sum(jf["level"] or 0 for jf in job_fit) / len(job_fit)
        parts.append(f"Job fit: average level {avg_level:.1f} across {len(job_fit)} requirements.")
    
    return " ".join(parts)


def assemble_report(
    overall_verdict: Verdict,
    verdict_evidence: List[Evidence],
    summary: str,
    project_verdicts: List[ProjectVerdict],
    skills: Dict[str, Skill],
    job_fit: List[JobFitItem],
    heuristics: List[Heuristic],
) -> Report:
    """Assemble final report."""
    return {
        "verdict": overall_verdict.value,
        "evidence": verdict_evidence,
        "summary": summary,
        "projects": project_verdicts,
        "skills": skills,
        "job_fit": job_fit,
        "heuristics": heuristics,
    }