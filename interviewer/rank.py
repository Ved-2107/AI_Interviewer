"""Deterministic ranking from reports."""

from __future__ import annotations
from typing import List, Dict, Any, Optional
from interviewer.types import Report, Ranking, RankingItem, Verdict


# Verdict tier for sorting
VERDICT_TIER = {
    "Author": 3,
    "Inconclusive": 2,
    "Not Author": 1,
}


def compute_weighted_job_fit(job_fit: List[Dict], must_have: List[str] = None) -> float:
    """Compute weighted job fit score."""
    if not job_fit:
        return 0.0
    
    must_have_set = set(must_have) if must_have else set()
    
    total_score = 0.0
    total_weight = 0.0
    
    for jf in job_fit:
        req = jf.get("requirement", "")
        level = jf.get("level")
        
        if level is None:
            continue
        
        weight = 2.0 if req in must_have_set else 1.0
        total_score += level * weight
        total_weight += weight
    
    return total_score / total_weight if total_weight > 0 else 0.0


def count_verified_claims(report: Report) -> int:
    """Count verified claims from project verdicts and skills."""
    count = 0
    for pv in report.get("projects", []):
        for ev in pv.get("evidence", []):
            if ev.get("type") == "answer":
                count += 1
    return count


def rank_candidates(
    job_description: str,
    reports: List[Dict[str, Any]],
    must_have_requirements: List[str] = None,
) -> Ranking:
    """Rank candidates deterministically from reports.
    
    Sort key (descending):
    1. Verdict tier (Author > Inconclusive > Not Author)
    2. Ownership level
    3. Weighted job-fit score (must-have weight 2, nice-to-have weight 1)
    4. Design reasoning level
    5. Understanding level
    6. Number of verified claims
    7. Candidate ID (ascending for tie-break)
    """
    
    ranked = []
    
    for entry in reports:
        candidate_id = entry["candidate"]
        report = entry["report"]
        
        verdict = report.get("verdict", "Inconclusive")
        verdict_score = VERDICT_TIER.get(verdict, 0)
        
        skills = report.get("skills", {})
        ownership_level = skills.get("ownership", {}).get("level") or 0
        design_level = skills.get("design_reasoning", {}).get("level") or 0
        understanding_level = skills.get("understanding", {}).get("level") or 0
        
        job_fit_score = compute_weighted_job_fit(report.get("job_fit", []), must_have_requirements)
        verified_count = count_verified_claims(report)
        
        ranked.append({
            "candidate": candidate_id,
            "report": report,
            "verdict_score": verdict_score,
            "ownership_level": ownership_level,
            "job_fit_score": job_fit_score,
            "design_level": design_level,
            "understanding_level": understanding_level,
            "verified_count": verified_count,
        })
    
    # Sort with deterministic tie-break
    ranked.sort(key=lambda x: (
        -x["verdict_score"],
        -x["ownership_level"],
        -x["job_fit_score"],
        -x["design_level"],
        -x["understanding_level"],
        -x["verified_count"],
        x["candidate"],  # Ascending for tie-break
    ))
    
    # Generate reasons
    ranking = []
    for i, r in enumerate(ranked):
        report = r["report"]
        verdict = report.get("verdict", "Inconclusive")
        
        reason_parts = []
        reason_parts.append(verdict)
        
        if r["ownership_level"]:
            reason_parts.append(f"ownership L{r['ownership_level']}")
        
        if r["job_fit_score"] > 0:
            reason_parts.append(f"job-fit avg {r['job_fit_score']:.1f}")
        
        if r["design_level"]:
            reason_parts.append(f"design L{r['design_level']}")
        
        if r["understanding_level"]:
            reason_parts.append(f"understanding L{r['understanding_level']}")
        
        if r["verified_count"]:
            reason_parts.append(f"{r['verified_count']} verified")
        
        # Add uncertainty suffix for Inconclusive
        if verdict == "Inconclusive":
            reason_parts.append("(uncertain: limited evidence)")
        
        reason = "; ".join(reason_parts)
        
        ranking.append({
            "candidate": r["candidate"],
            "reason": reason,
        })
    
    return {"ranking": ranking}


def verify_ranking_deterministic(reports: List[Dict], job_description: str) -> bool:
    """Verify ranking is deterministic by running twice."""
    rank1 = rank_candidates(job_description, reports)
    rank2 = rank_candidates(job_description, reports)
    
    return rank1 == rank2


def verify_ranking_order_independent(reports: List[Dict], job_description: str) -> bool:
    """Verify ranking is order-independent by shuffling input."""
    import random
    
    rank1 = rank_candidates(job_description, reports)
    
    shuffled = reports.copy()
    random.shuffle(shuffled)
    rank2 = rank_candidates(job_description, shuffled)
    
    return rank1 == rank2