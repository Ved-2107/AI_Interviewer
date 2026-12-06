"""Verdict and level computation with heuristics registry."""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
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
    area_turns = [t for t in turn_records if t.area == area.value and t.project == project_name]
    
    if not area_turns:
        # Check if area was asked at all
        any_area_turns = [t for t in turn_records if t.area == area.value]
        if not any_area_turns:
            return {"level": None, "evidence": []}
        # Asked but didn't reach L1
        return {"level": None, "evidence": []}
    
    # Level 1: Any turn with coverage >= H6_pass at target_level 1
    l1_turns = [t for t in area_turns if getattr(t, 'target_level', 1) == 1 and t.coverage_ratio >= 0.6]
    if not l1_turns:
        return {"level": None, "evidence": []}
    
    level = 1
    evidence = []
    for t in l1_turns:
        for j in t.judgments:
            if j.label in ("present", "partial") and j.answer_quotes:
                evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
        evidence.extend([e for e in t.evidence if e.get("type") == "code"])
    
    # Level 2: Need L1 + turn with target_level 2 coverage >= H6_pass
    l2_turns = [t for t in area_turns if getattr(t, 'target_level', 1) >= 2 and t.coverage_ratio >= 0.6]
    if l2_turns:
        level = 2
        for t in l2_turns:
            for j in t.judgments:
                if j.label in ("present", "partial") and j.answer_quotes:
                    evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
    
    # Level 3: Need L2 + turn with target_level 3 coverage >= H6_pass
    l3_turns = [t for t in area_turns if getattr(t, 'target_level', 1) >= 3 and t.coverage_ratio >= 0.6]
    if l3_turns:
        level = 3
        for t in l3_turns:
            for j in t.judgments:
                if j.label in ("present", "partial") and j.answer_quotes:
                    evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
    
    # Level 4: Need L3 + turn with target_level 4 coverage >= H6_pass (T4 question)
    l4_turns = [t for t in area_turns if getattr(t, 'target_level', 1) >= 4 and t.coverage_ratio >= 0.6]
    if l4_turns:
        level = 4
        for t in l4_turns:
            for j in t.judgments:
                if j.label in ("present", "partial") and j.answer_quotes:
                    evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
    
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
    ownership_turns = [t for t in project_turns if t.area == "ownership"]
    understanding_turns = [t for t in project_turns if t.area == "understanding"]
    
    evidence = []
    
    # Check for Not Author: >= 2 independent contradictions on claimed parts
    contradictions = []
    for t in project_turns:
        for c in t.contradictions:
            contradictions.append(c)
    
    independent_contradictions = len(set(contradictions))
    
    # Check for Author: identity resolved OR consistent answers + ownership probe passed
    ownership_passed = any(t.coverage_ratio >= 0.6 for t in ownership_turns)
    ownership_contradicted = any(t.contradictions for t in ownership_turns)
    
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
    if independent_contradictions >= 2:
        verdict = Verdict.NOT_AUTHOR
    elif (identity_resolved or ownership_passed) and not ownership_contradicted and independent_contradictions == 0:
        verdict = Verdict.AUTHOR
    else:
        verdict = Verdict.INCONCLUSIVE
    
    return {
        "name": project_name,
        "repo": repo_name,
        "verdict": verdict,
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
    top_verdict = next((pv["verdict"] for pv in project_verdicts if pv["name"] == top_project_name), Verdict.INCONCLUSIVE)
    
    any_not_author = any(pv["verdict"] == Verdict.NOT_AUTHOR for pv in project_verdicts)
    
    evidence = []
    for pv in project_verdicts:
        evidence.extend(pv["evidence"])
    
    if top_verdict == Verdict.NOT_AUTHOR:
        return Verdict.NOT_AUTHOR, evidence
    elif top_verdict == Verdict.AUTHOR and not any_not_author:
        return Verdict.AUTHOR, evidence
    else:
        return Verdict.INCONCLUSIVE, evidence


def compute_job_fit(
    jd_requirements: List[str],
    turn_records: List[TurnRecord],
    project_verdicts: List[ProjectVerdict],
) -> List[JobFitItem]:
    """Compute job fit per requirement."""
    job_fit = []
    
    for i, req in enumerate(jd_requirements):
        req_id = f"R{i+1:03d}"
        
        # Find turns tagged with this requirement
        req_turns = [t for t in turn_records if req_id in getattr(t, 'jd_requirement_ids', [])]
        
        if not req_turns:
            # Check if code implements it
            level = None
            evidence = [{"type": "job_description", "quote": req}]
        else:
            # Compute level from turns
            covered = sum(1 for t in req_turns if t.coverage_ratio >= 0.6)
            total = len(req_turns)
            
            if covered == total and total > 0:
                level = 3  # Strong evidence
            elif covered > 0:
                level = 2
            else:
                level = 1
            
            evidence = [{"type": "job_description", "quote": req}]
            for t in req_turns:
                for j in t.judgments:
                    if j.label in ("present", "partial") and j.answer_quotes:
                        evidence.append({"type": "answer", "turn": t.turn, "quote": j.answer_quotes[0]})
        
        job_fit.append({
            "requirement": req,
            "level": level,
            "evidence": evidence,
        })
    
    return job_fit


def generate_summary(
    overall_verdict: Verdict,
    project_verdicts: List[ProjectVerdict],
    skills: Dict[str, Skill],
    job_fit: List[JobFitItem],
) -> str:
    """Generate human-readable summary."""
    parts = []
    
    parts.append(f"Overall verdict: {overall_verdict}.")
    
    # Project verdicts
    for pv in project_verdicts:
        parts.append(f"{pv['name']}: {pv['verdict']}.")
    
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
        "verdict": overall_verdict,
        "evidence": verdict_evidence,
        "summary": summary,
        "projects": project_verdicts,
        "skills": skills,
        "job_fit": job_fit,
        "heuristics": heuristics,
    }