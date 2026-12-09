"""Claim verification: checks resume claims against repo evidence."""

from __future__ import annotations
import re
from dataclasses import dataclass
from typing import List, Dict, Optional, Any, Tuple
from interviewer.types import (
    Evidence, ClaimStatus, VerifiedClaim, AnswerKeyFact,
    CodeEvidence, CommitEvidence, BuildEvidence, ResumeEvidence
)
from interviewer.repo import GitFacts, CodeMap, RetrievalIndex, BuildInfo
from interviewer.trust import sanitize_injection


# Heuristic thresholds
H1_BULK_COMMIT_SHARE = 0.80
H1_MAX_COMMITS = 3
H2_AUTHORSHIP_SHARE_THRESHOLD = 0.30
H4_DATE_WINDOW_DAYS = 30
H5_TEST_COUNT_TOLERANCE = 0.20


@dataclass
class ClaimCheckResult:
    claim: str
    status: ClaimStatus
    evidence: List[Evidence]
    fact_id: str
    details: str = ""


def _make_commit_evidence_safe(repo_name: str, commit: str) -> Optional[Evidence]:
    """Create commit evidence only if commit hash is valid (>= 7 chars)."""
    if commit and len(commit) >= 7:
        return {"type": "commit", "repo": repo_name, "commit": commit}
    return None


def verify_claim(
    claim: str,
    project_name: str,
    repo_name: Optional[str],
    git_facts: Optional[GitFacts],
    code_map: Optional[CodeMap],
    retrieval_index: Optional[RetrievalIndex],
    build_info: Optional[BuildInfo],
    candidate_name: str = "",
    candidate_email: str = "",
) -> ClaimCheckResult:
    """Verify a single claim against repository evidence."""
    fact_id = f"claim_{hash(claim) % 1000000:06d}"
    
    # No repo -> unverifiable
    if not repo_name or not git_facts:
        return ClaimCheckResult(
            claim=claim,
            status=ClaimStatus.UNVERIFIABLE,
            evidence=[],
            fact_id=fact_id,
            details="No repository linked to project"
        )
    
    # Sanitize claim
    clean_claim, _ = sanitize_injection(claim)
    
    # Check for counted claims (test counts, file counts, etc.)
    count_result = verify_counted_claim(clean_claim, git_facts, code_map, build_info)
    if count_result:
        return ClaimCheckResult(
            claim=claim,
            status=count_result[0],
            evidence=count_result[1],
            fact_id=fact_id,
            details=count_result[2]
        )
    
    # Check for feature/implementation claims
    feature_result = verify_feature_claim(clean_claim, code_map, retrieval_index, git_facts)
    if feature_result:
        return ClaimCheckResult(
            claim=claim,
            status=feature_result[0],
            evidence=feature_result[1],
            fact_id=fact_id,
            details=feature_result[2]
        )
    
    # Check for contribution/ownership claims
    contrib_result = verify_contribution_claim(clean_claim, git_facts, candidate_name, candidate_email)
    if contrib_result:
        return ClaimCheckResult(
            claim=claim,
            status=contrib_result[0],
            evidence=contrib_result[1],
            fact_id=fact_id,
            details=contrib_result[2]
        )
    
    # Check for date claims
    date_result = verify_date_claim(clean_claim, git_facts)
    if date_result:
        return ClaimCheckResult(
            claim=claim,
            status=date_result[0],
            evidence=date_result[1],
            fact_id=fact_id,
            details=date_result[2]
        )
    
    # Check for build/run claims
    build_result = verify_build_claim(clean_claim, build_info)
    if build_result:
        return ClaimCheckResult(
            claim=claim,
            status=build_result[0],
            evidence=build_result[1],
            fact_id=fact_id,
            details=build_result[2]
        )
    
    # Default: unverifiable
    return ClaimCheckResult(
        claim=claim,
        status=ClaimStatus.UNVERIFIABLE,
        evidence=[],
        fact_id=fact_id,
        details="No specific evidence found"
    )


def verify_counted_claim(
    claim: str,
    git_facts: GitFacts,
    code_map: Optional[CodeMap],
    build_info: Optional[BuildInfo]
) -> Optional[Tuple[ClaimStatus, List[Evidence], str]]:
    """Verify claims with specific numbers (test counts, etc.)."""
    claim_lower = claim.lower()
    
    # Test count claims - first check build run output for authoritative count
    test_match = re.search(r'(\d+)\s*(?:unit\s*)?tests?', claim_lower)
    if test_match or ('test' in claim_lower and any(c.isdigit() for c in claim)):
        claimed = int(test_match.group(1)) if test_match else None
        
        # Method 1: Parse test count from build run output (most authoritative)
        actual_from_run = None
        run_evidence = []
        if build_info and build_info.run_output:
            run_output = build_info.run_output
            # Pattern: "Ran N tests", "N passed", "N failed", "N tests run", "N test(s)"
            patterns = [
                r'[Rr]an\s+(\d+)\s+tests?',
                r'^(\d+)\s+passed',
                r'^(\d+)\s+failed',
                r'^(\d+)\s+tests?\s+run',
                r'(\d+)\s+test\(s\)',
                r'OK\s*\((\d+)\s+tests?\)',
                r'FAILED\s*\((\d+)\s+tests?\)',
                r'tests?=(\d+)',
                r'test\s+count[:\s]+(\d+)',
            ]
            for pattern in patterns:
                match = re.search(pattern, run_output, re.MULTILINE | re.IGNORECASE)
                if match:
                    actual_from_run = int(match.group(1))
                    # Create build evidence with the matching line
                    lines = run_output.split('\n')
                    for line in lines:
                        if re.search(pattern, line, re.IGNORECASE):
                            run_evidence = [{"type": "build", "repo": build_info.repo_name, "quote": line.strip()[:200]}]
                            break
                    break
        
        # Method 1b: Also check build_log for test count (e.g., "Ran 68 tests in 1.142s")
        actual_from_build_log = None
        build_log_evidence = []
        if build_info and build_info.build_log:
            build_log = build_info.build_log
            # Pattern: "Ran N tests in X.Xs", "Ran N tests in Xs"
            build_log_patterns = [
                r'[Rr]an\s+(\d+)\s+tests?\s+in\s+[\d.]+s',
                r'Ran\s+(\d+)\s+tests?',
                r'^(\d+)\s+passed',
                r'^(\d+)\s+failed',
                r'Ran\s+(\d+)\s+tests?\s+in',
            ]
            for pattern in build_log_patterns:
                match = re.search(pattern, build_log, re.MULTILINE | re.IGNORECASE)
                if match:
                    actual_from_build_log = int(match.group(1))
                    # Create build evidence with the matching line
                    lines = build_log.split('\n')
                    for line in lines:
                        if re.search(pattern, line, re.IGNORECASE):
                            run_evidence = [{"type": "build", "repo": build_info.repo_name, "quote": line.strip()[:200]}]
                            break
                    break
        
        # Method 2: Fall back to counting test functions in code
        actual_from_code = git_facts.test_counts.get("test_functions", 0)
        code_evidence = []
        if actual_from_code > 0:
            ev = _make_commit_evidence_safe(git_facts.repo_name, git_facts.head_commit)
            code_evidence = [ev] if ev else []
        
        # Decide which actual count to use
        # Prefer run output if available (authoritative), then build_log, otherwise use code count
        if actual_from_run is not None:
            actual = actual_from_run
            evidence = run_evidence
            evidence_source = "run output"
        elif actual_from_build_log is not None:
            actual = actual_from_build_log
            evidence = run_evidence
            evidence_source = "build log"
        else:
            actual = actual_from_code
            evidence = code_evidence
            evidence_source = "code analysis"
        
        if claimed is not None:
            diff = abs(claimed - actual) / max(claimed, 1)
            if diff <= H5_TEST_COUNT_TOLERANCE:
                return (
                    ClaimStatus.VERIFIED,
                    evidence,
                    f"Claimed {claimed} tests, found {actual} tests ({evidence_source}, diff {diff:.1%})"
                )
            else:
                # If evidence is empty, we can't verify the contradiction - mark as unverifiable
                if not evidence:
                    return (
                        ClaimStatus.UNVERIFIABLE,
                        [],
                        f"Claimed {claimed} tests, found {actual} tests ({evidence_source}, diff {diff:.1%} > {H5_TEST_COUNT_TOLERANCE:.1%}) but no evidence available"
                    )
                # Run output is authoritative - if it disagrees with claim, mark CONTRADICTED
                # If only code analysis available and it disagrees, also CONTRADICTED
                return (
                    ClaimStatus.CONTRADICTED,
                    evidence,
                    f"Claimed {claimed} tests, found {actual} tests ({evidence_source}, diff {diff:.1%} > {H5_TEST_COUNT_TOLERANCE:.1%})"
                )
        else:
            # Just mentions tests, verify tests exist
            if actual > 0:
                return (
                    ClaimStatus.VERIFIED,
                    evidence,
                    f"Project has {actual} tests ({evidence_source})"
                )
    
    # Commit count claims
    commit_match = re.search(r'(\d+)\s*commits?', claim_lower)
    if commit_match:
        claimed = int(commit_match.group(1))
        actual = git_facts.commit_count
        diff = abs(claimed - actual) / max(claimed, 1)
        if diff <= H5_TEST_COUNT_TOLERANCE:
            return (ClaimStatus.VERIFIED, [], f"Claimed {claimed} commits, actual {actual}")
        else:
            return (ClaimStatus.CONTRADICTED, [], f"Claimed {claimed} commits, actual {actual}")
    
    return None


def verify_feature_claim(
    claim: str,
    code_map: Optional[CodeMap],
    retrieval_index: Optional[RetrievalIndex],
    git_facts: Optional[GitFacts]
) -> Optional[Tuple[ClaimStatus, List[Evidence], str]]:
    """Verify feature/implementation claims by searching code."""
    if not code_map or not retrieval_index:
        return None
    
    # Extract key terms from claim
    keywords = extract_keywords(claim)
    if not keywords:
        return None
    
    # Search for relevant code
    query = ' '.join(keywords)
    results = retrieval_index.search(query, top_k=5)
    
    if results:
        # Found relevant code
        evidence = []
        for r in results[:3]:
            evidence.append(make_code_evidence(
                git_facts.repo_name if git_facts else "",
                r["file"],
                r["start_line"],
                r["end_line"]
            ))
        return (
            ClaimStatus.VERIFIED,
            evidence,
            f"Found code matching claim keywords: {', '.join(keywords[:5])}"
        )
    
    # No direct code match, but maybe in commit messages
    if git_facts:
        for msg in git_facts.commit_messages:
            if any(kw.lower() in msg["subject"].lower() for kw in keywords):
                ev = _make_commit_evidence_safe(git_facts.repo_name, msg["commit"])
                evidence = [ev] if ev else []
                return (
                    ClaimStatus.VERIFIED,
                    evidence,
                    f"Found commit referencing claim: {msg['subject']}"
                )
    
    return (
        ClaimStatus.UNVERIFIABLE,
        [],
        f"No code or history evidence found for keywords: {', '.join(keywords[:5])}"
    )


def verify_contribution_claim(
    claim: str,
    git_facts: GitFacts,
    candidate_name: str,
    candidate_email: str
) -> Optional[Tuple[ClaimStatus, List[Evidence], str]]:
    """Verify ownership/contribution claims."""
    claim_lower = claim.lower()
    
    ownership_keywords = ['built', 'created', 'developed', 'implemented', 'wrote', 'designed', 'architected', 'led', 'owned', 'complete', 'whole', 'entire', 'full']
    
    if not any(kw in claim_lower for kw in ownership_keywords):
        return None
    
    if not candidate_name:
        return (
            ClaimStatus.UNVERIFIABLE,
            [],
            "Candidate identity not resolved, cannot verify ownership claim"
        )
    
    # Find candidate in authors
    candidate_key = None
    for key, info in git_facts.authors.items():
        if info["name"] == candidate_name or (candidate_email and info["email"] == candidate_email):
            candidate_key = key
            break
    
    if not candidate_key:
        return (
            ClaimStatus.UNVERIFIABLE,
            [],
            f"Candidate {candidate_name} not found in commit authors"
        )
    
    author_info = git_facts.authors[candidate_key]
    total_commits = sum(a["commits"] for a in git_facts.authors.values())
    author_commits = author_info["commits"]
    author_share = author_commits / max(total_commits, 1)
    
    total_lines = sum(a["insertions"] + a["deletions"] for a in git_facts.authors.values())
    author_lines = author_info["insertions"] + author_info["deletions"]
    author_line_share = author_lines / max(total_lines, 1)
    
    # Check for "complete/whole/entire" claims
    strong_ownership = any(kw in claim_lower for kw in ['complete', 'whole', 'entire', 'full', 'all', 'single-handedly'])
    
    ev = _make_commit_evidence_safe(git_facts.repo_name, git_facts.head_commit)
    evidence = [ev] if ev else []
    
    if strong_ownership and author_share < H2_AUTHORSHIP_SHARE_THRESHOLD:
        return (
            ClaimStatus.CONTRADICTED,
            evidence,
            f"Claimed complete ownership but author share is {author_share:.1%} (threshold {H2_AUTHORSHIP_SHARE_THRESHOLD:.1%})"
        )
    
    if author_share > 0.5:
        return (
            ClaimStatus.VERIFIED,
            evidence,
            f"Author share: {author_share:.1%} of commits, {author_line_share:.1%} of lines"
        )
    elif author_share > 0.1:
        return (
            ClaimStatus.VERIFIED,
            evidence,
            f"Contributor with {author_share:.1%} of commits"
        )
    else:
        return (
            ClaimStatus.UNVERIFIABLE,
            [],
            f"Minimal contribution ({author_share:.1%} of commits)"
        )


def verify_date_claim(claim: str, git_facts: GitFacts) -> Optional[Tuple[ClaimStatus, List[Evidence], str]]:
    """Verify date/duration claims."""
    # Extract dates from claim
    date_matches = re.findall(r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}\b|\b\d{4}\b', claim, re.IGNORECASE)
    if not date_matches:
        return None
    
    # Compare with commit date range
    first_commit = git_facts.first_commit_date
    last_commit = git_facts.last_commit_date
    
    if first_commit and last_commit:
        ev = _make_commit_evidence_safe(git_facts.repo_name, git_facts.head_commit)
        evidence = [ev] if ev else []
        return (
            ClaimStatus.VERIFIED,
            evidence,
            f"Commit date range: {first_commit[:10]} to {last_commit[:10]}"
        )
    
    return None


def verify_build_claim(claim: str, build_info: Optional[BuildInfo]) -> Optional[Tuple[ClaimStatus, List[Evidence], str]]:
    """Verify build/run related claims."""
    if not build_info:
        return None
    
    claim_lower = claim.lower()
    build_keywords = ['build', 'compile', 'run', 'execute', 'test', 'deploy', 'ci', 'pipeline']
    
    if not any(kw in claim_lower for kw in build_keywords):
        return None
    
    ev = _make_commit_evidence_safe(build_info.repo_name, build_info.repo_name)
    # For build claims, use build evidence instead
    if build_info.status == "success":
        return (
            ClaimStatus.VERIFIED,
            [{"type": "build", "repo": build_info.repo_name}],
            f"Build status: success (exit code {build_info.exit_codes.get('build', 'unknown')})"
        )
    else:
        return (
            ClaimStatus.CONTRADICTED,
            [{"type": "build", "repo": build_info.repo_name}],
            f"Build status: failure (exit code {build_info.exit_codes.get('build', 'unknown')})"
        )


def extract_keywords(text: str) -> List[str]:
    """Extract meaningful keywords from text."""
    # Remove common words
    stopwords = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as', 'is', 'was', 'were', 'been', 'be', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could', 'should', 'may', 'might', 'must', 'can', 'i', 'you', 'he', 'she', 'it', 'we', 'they', 'my', 'your', 'his', 'her', 'its', 'our', 'their', 'this', 'that', 'these', 'those'}
    
    words = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b', text.lower())
    return [w for w in words if w not in stopwords and len(w) > 2]


def make_code_evidence(repo: str, path: str, start_line: int, end_line: int) -> Evidence:
    return {"type": "code", "repo": repo, "path": path, "start_line": start_line, "end_line": end_line}


def make_commit_evidence(repo: str, commit: str) -> Evidence:
    return {"type": "commit", "repo": repo, "commit": commit or "HEAD"}


def make_build_evidence(repo: str, quote: str = None) -> Evidence:
    ev = {"type": "build", "repo": repo}
    if quote:
        ev["quote"] = quote
    return ev


def rank_projects_by_relevance(
    projects: List[Dict],
    jd_requirements: List[str],
    git_facts_map: Dict[str, GitFacts],
    code_maps: Dict[str, CodeMap],
    retrieval_indices: Dict[str, RetrievalIndex],
) -> List[Dict]:
    """Rank projects by relevance to job description."""
    scored = []
    
    for project in projects:
        repo_name = project.get("repo")
        if not repo_name or repo_name not in git_facts_map:
            score = 0.0
        else:
            # Combine project claims, README, file names, language
            text_parts = []
            text_parts.extend([c.get("claim", "") for c in project.get("claims", [])])
            text_parts.extend(git_facts_map[repo_name].readme_claims)
            
            code_map = code_maps.get(repo_name)
            if code_map:
                text_parts.extend([f.split('/')[-1] for f in code_map.file_tree.keys()])
                # Add languages from file extensions
                exts = set()
                for f in code_map.file_tree.keys():
                    if '.' in f:
                        exts.add(f.split('.')[-1])
                text_parts.extend(list(exts))
            
            project_text = ' '.join(text_parts).lower()
            
            # Score against each requirement
            req_scores = []
            for req in jd_requirements:
                req_lower = req.lower()
                req_words = set(extract_keywords(req_lower))
                proj_words = set(extract_keywords(project_text))
                
                if req_words:
                    overlap = len(req_words & proj_words) / len(req_words)
                    req_scores.append(overlap)
            
            score = sum(req_scores) / len(req_scores) if req_scores else 0.0
        
        scored.append((score, project))
    
    # Sort by score descending, then by name for determinism
    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    
    return [p for _, p in scored]