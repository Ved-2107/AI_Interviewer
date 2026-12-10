"""Interview plan: budgets 10 questions across 4 areas with multi-tagging."""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Set
from interviewer.types import QuestionPlan, Area, ParsedJD, GitFacts, CodeMap, AnswerKeyFact
from interviewer.repo import RetrievalIndex


def get_file_line_count(code_map: CodeMap, path: str) -> int:
    """Get the actual line count for a file from the code map.
    
    Args:
        code_map: The code map containing file chunks
        path: File path
    
    Returns:
        Line count for the file, or 0 if not found
    """
    if not code_map or not code_map.chunks:
        return 0
    max_line = 0
    for chunk in code_map.chunks:
        f = chunk.get("file", "")
        end_line = chunk.get("end_line", 0)
        if f == path and end_line > max_line:
            max_line = end_line
    return max_line


# Template families (from design doc)
TEMPLATE_FAMILIES = {
    "T1_what": {
        "area": Area.UNDERSTANDING,
        "target_level": 1,
        "description": "What does the project do? (README + entrypoint)",
    },
    "T2_how": {
        "area": Area.UNDERSTANDING,
        "target_level": 2,
        "description": "How does it work? (core flow trace)",
    },
    "T3_why": {
        "area": Area.DESIGN_REASONING,
        "target_level": 3,
        "description": "Why this design? (history: instead_of, refactor, constants)",
    },
    "T4_adapt": {
        "area": Area.DESIGN_REASONING,
        "target_level": 4,
        "description": "Adapt to new constraint (10x input, crash safety, new backend)",
    },
    "T5_ownership": {
        "area": Area.OWNERSHIP,
        "target_level": 2,
        "description": "Ownership probe (walk through fix commit, what built first, why change X)",
    },
    "T6_job_fit": {
        "area": Area.JOB_FIT,
        "target_level": 2,
        "description": "Job fit: where does project handle requirement R?",
    },
    "T7_run_output": {
        "area": Area.UNDERSTANDING,
        "target_level": 1,
        "description": "Run output question (what does it print when...)",
    },
}


@dataclass
class PlanContext:
    projects: List[Dict]
    jd: ParsedJD
    git_facts_map: Dict[str, GitFacts]
    code_maps: Dict[str, CodeMap]
    retrieval_indices: Dict[str, RetrievalIndex]
    build_infos: Dict[str, any]
    identity_resolved: Dict[str, bool]
    candidate_name: str = ""


MAX_QUESTION_LENGTH = 220


def cap_question(text: str) -> str:
    """Cap question at word boundary, ensure it ends with ?, max 220 chars."""
    text = text.rstrip()
    if text.endswith('?'):
        text = text[:-1]
    if len(text) <= MAX_QUESTION_LENGTH - 1:
        return text + '?'
    # Truncate at word boundary
    truncated = text[:MAX_QUESTION_LENGTH - 1]
    last_space = truncated.rfind(' ')
    if last_space > MAX_QUESTION_LENGTH * 0.7:
        truncated = truncated[:last_space]
    return truncated.rstrip('. ') + '?'


def cap_focus(text: str, max_len: int = 80) -> str:
    """Cap focus text at word boundary for display purposes."""
    text = text.rstrip()
    if len(text) <= max_len:
        return text
    truncated = text[:max_len]
    last_space = truncated.rfind(' ')
    if last_space > max_len * 0.7:
        truncated = truncated[:last_space]
    return truncated.rstrip('. ') + '...'


def create_interview_plan(ctx: PlanContext) -> List[QuestionPlan]:
    """Create a 10-question interview plan with multi-tagging."""
    plans = []
    question_id = 0
    
    # Get top project (most relevant)
    top_project = ctx.projects[0] if ctx.projects else None
    other_projects = ctx.projects[1:] if len(ctx.projects) > 1 else []
    
    # Track coverage
    area_counts = {Area.OWNERSHIP: 0, Area.UNDERSTANDING: 0, Area.DESIGN_REASONING: 0, Area.JOB_FIT: 0}
    project_coverage = {p["name"]: 0 for p in ctx.projects}
    jd_coverage = {req: 0 for req in ctx.jd.requirements}
    
    # 1. T1 What - top project (L1 understanding)
    if top_project:
        plans.append(make_t1_question(question_id, top_project, ctx))
        question_id += 1
        area_counts[Area.UNDERSTANDING] += 1
        project_coverage[top_project["name"]] += 1
    
    # 2. T2 How - top project (L2 understanding)
    if top_project:
        plans.append(make_t2_question(question_id, top_project, ctx))
        question_id += 1
        area_counts[Area.UNDERSTANDING] += 1
        project_coverage[top_project["name"]] += 1
    
    # 3. T5 Ownership - top project (history-anchored)
    if top_project:
        plans.append(make_t5_question(question_id, top_project, ctx))
        question_id += 1
        area_counts[Area.OWNERSHIP] += 1
        project_coverage[top_project["name"]] += 1
    
    # 4. T3 Why - top project (design reasoning L3)
    if top_project:
        plans.append(make_t3_question(question_id, top_project, ctx))
        question_id += 1
        area_counts[Area.DESIGN_REASONING] += 1
        project_coverage[top_project["name"]] += 1
    
    # 5. T6 Job Fit - top project + top must-have requirement
    if top_project and ctx.jd.must_have:
        plans.append(make_t6_question(question_id, top_project, ctx.jd.must_have[0], ctx))
        question_id += 1
        area_counts[Area.JOB_FIT] += 1
        project_coverage[top_project["name"]] += 1
        jd_coverage[ctx.jd.must_have[0]] += 1
    
    # 6. T1 What - second project (if exists)
    if other_projects:
        plans.append(make_t1_question(question_id, other_projects[0], ctx))
        question_id += 1
        area_counts[Area.UNDERSTANDING] += 1
        project_coverage[other_projects[0]["name"]] += 1
    
    # 7. T5 Ownership - second project or follow-up on top
    if other_projects:
        plans.append(make_t5_question(question_id, other_projects[0], ctx))
        question_id += 1
        area_counts[Area.OWNERSHIP] += 1
        project_coverage[other_projects[0]["name"]] += 1
    elif top_project and area_counts[Area.OWNERSHIP] < 2:
        plans.append(make_t5_question(question_id, top_project, ctx, follow_up=True))
        question_id += 1
        area_counts[Area.OWNERSHIP] += 1
        project_coverage[top_project["name"]] += 1
    
    # 8. T4 Adapt - top project (L4)
    if top_project:
        plans.append(make_t4_question(question_id, top_project, ctx))
        question_id += 1
        area_counts[Area.DESIGN_REASONING] += 1
        project_coverage[top_project["name"]] += 1
    
    # 9. T6 Job Fit - second must-have or nice-to-have
    if ctx.jd.must_have and len(ctx.jd.must_have) > 1:
        target_project = other_projects[0] if other_projects else top_project
        if target_project:
            plans.append(make_t6_question(question_id, target_project, ctx.jd.must_have[1], ctx))
            question_id += 1
            area_counts[Area.JOB_FIT] += 1
            project_coverage[target_project["name"]] += 1
            jd_coverage[ctx.jd.must_have[1]] += 1
    elif ctx.jd.nice_to_have:
        target_project = other_projects[0] if other_projects else top_project
        if target_project:
            plans.append(make_t6_question(question_id, target_project, ctx.jd.nice_to_have[0], ctx))
            question_id += 1
            area_counts[Area.JOB_FIT] += 1
            project_coverage[target_project["name"]] += 1
            jd_coverage[ctx.jd.nice_to_have[0]] += 1
    
    # 10. Reserve: T7 Run Output or T2 How follow-up
    if top_project:
        # Check if build succeeded and has run output
        build_info = ctx.build_infos.get(top_project.get("repo", ""))
        if build_info and getattr(build_info, 'status', '') == "success" and getattr(build_info, 'run_output', None):
            plans.append(make_t7_question(question_id, top_project, ctx))
        else:
            plans.append(make_t2_question(question_id, top_project, ctx, follow_up=True))
        question_id += 1
    
    # Ensure we have at most 10 questions
    plans = plans[:10]
    
    # Add multi-tags: each question can cover multiple areas/requirements
    for plan in plans:
        plan.jd_requirement_ids = assign_jd_requirements(plan, ctx.jd)
    
    return plans


def make_t1_question(qid: int, project: Dict, ctx: PlanContext) -> QuestionPlan:
    """T1: What does the project do?"""
    repo = project.get("repo")
    evidence = []
    if repo and repo in ctx.code_maps:
        gf = ctx.git_facts_map[repo]
        if gf.entrypoints:
            entrypoint = gf.entrypoints[0]
            cm = ctx.code_maps.get(repo)
            end_line = get_file_line_count(cm, entrypoint) if cm else 30
            end_line = min(end_line, 30) if end_line > 0 else 30
            evidence.append({"type": "code", "repo": repo, "path": entrypoint, "start_line": 1, "end_line": end_line})
        if gf.readme_claims:
            evidence.append({"type": "commit", "repo": repo, "commit": "HEAD"})
    
    # T1_what template doesn't use {focus}, so focus is just for plan display
    return QuestionPlan(
        area=Area.UNDERSTANDING,
        focus="Project purpose and entrypoint",
        project=project["name"],
        target_level=1,
        jd_requirement_ids=[],
        template_id="T1_what",
        answer_key=[
            AnswerKeyFact(
                fact_id=f"q{qid}_purpose",
                text="Candidate describes the project's main purpose/function",
                evidence=evidence,
                anchors=["purpose", "function", "does", "project", project["name"].lower()]
            ),
            AnswerKeyFact(
                fact_id=f"q{qid}_entrypoint",
                text="Candidate identifies main entrypoint or starting point",
                evidence=evidence,
                anchors=["main", "entry", "start", "run", "execute"]
            ),
        ]
    )


def make_t2_question(qid: int, project: Dict, ctx: PlanContext, follow_up: bool = False) -> QuestionPlan:
    """T2: How does it work? (core flow trace)"""
    repo = project.get("repo")
    evidence = []
    if repo and repo in ctx.code_maps:
        cm = ctx.code_maps[repo]
        if cm.entrypoints:
            entrypoint = cm.entrypoints[0]
            end_line = get_file_line_count(cm, entrypoint)
            evidence.append({"type": "code", "repo": repo, "path": entrypoint, "start_line": 1, "end_line": end_line})
    
    # T2_how template doesn't use {focus} (complete sentence), T2_how_alt does
    focus = "core data flow" if not follow_up else "specific component"
    
    return QuestionPlan(
        area=Area.UNDERSTANDING,
        focus=focus,
        project=project["name"],
        target_level=2,
        jd_requirement_ids=[],
        template_id="T2_how",
        answer_key=[
            AnswerKeyFact(
                fact_id=f"q{qid}_flow",
                text="Candidate traces data/control flow through main components",
                evidence=evidence,
                anchors=["flow", "process", "handle", "call", "function", "method", "step"]
            ),
            AnswerKeyFact(
                fact_id=f"q{qid}_components",
                text="Candidate names key modules/functions in the flow",
                evidence=evidence,
                anchors=["module", "function", "class", "component", "service"]
            ),
        ]
    )


def make_t3_question(qid: int, project: Dict, ctx: PlanContext) -> QuestionPlan:
    """T3: Why this design? (from history)"""
    repo = project.get("repo")
    evidence = []
    anchor_facts = []
    focus_subject = "key design choices"
    
    if repo and repo in ctx.git_facts_map:
        gf = ctx.git_facts_map[repo]
        # Find interesting commits
        for msg in gf.commit_messages:
            if msg["classification"] in ("instead_of", "refactor", "fix"):
                evidence.append({"type": "commit", "repo": repo, "commit": msg["commit"]})
                anchor_facts.append(msg["subject"])
                if len(anchor_facts) >= 1:
                    focus_subject = msg["subject"][:60]
                    break
    
    return QuestionPlan(
        area=Area.DESIGN_REASONING,
        focus=focus_subject,
        project=project["name"],
        target_level=3,
        jd_requirement_ids=[],
        template_id="T3_why",
        answer_key=[
            AnswerKeyFact(
                fact_id=f"q{qid}_tradeoff",
                text="Candidate explains a trade-off and the alternative considered",
                evidence=evidence,
                anchors=["tradeoff", "trade-off", "instead", "alternative", "chose", "decided", "because", "reason"]
            ),
            AnswerKeyFact(
                fact_id=f"q{qid}_history",
                text="Candidate references actual commit history or design evolution",
                evidence=evidence,
                anchors=["commit", "changed", "refactor", "rewrite", "switched", "replaced"]
            ),
        ]
    )


def make_t4_question(qid: int, project: Dict, ctx: PlanContext) -> QuestionPlan:
    """T4: Adapt to new constraint (L4)"""
    repo = project.get("repo")
    evidence = []
    
    if repo and repo in ctx.code_maps:
        cm = ctx.code_maps[repo]
        # Find files that would need changes
        for f in list(cm.file_tree.keys())[:3]:
            end_line = get_file_line_count(cm, f)
            evidence.append({"type": "code", "repo": repo, "path": f, "start_line": 1, "end_line": end_line})
    
    # Counterfactual constraints (focus is a noun phrase; template: "If {focus} became a requirement for {project}...")
    constraints = [
        "10x larger input",
        "crash survival mid-write",
        "a second storage backend",
        "concurrent access support",
        "50% memory reduction",
    ]
    focus = constraints[qid % len(constraints)]
    
    return QuestionPlan(
        area=Area.DESIGN_REASONING,
        focus=focus,
        project=project["name"],
        target_level=4,
        jd_requirement_ids=[],
        template_id="T4_adapt",
        answer_key=[
            AnswerKeyFact(
                fact_id=f"q{qid}_bottleneck",
                text="Candidate identifies current bottleneck or limitation",
                evidence=evidence,
                anchors=["bottleneck", "limit", "scale", "performance", "memory", "cpu", "io", "concurrent"]
            ),
            AnswerKeyFact(
                fact_id=f"q{qid}_changes",
                text="Candidate describes specific modules/files/data structures to change",
                evidence=evidence,
                anchors=["change", "modify", "refactor", "replace", "add", "new", "implement", "module", "class", "function"]
            ),
            AnswerKeyFact(
                fact_id=f"q{qid}_tradeoff",
                text="Candidate explains trade-offs of the proposed changes",
                evidence=evidence,
                anchors=["tradeoff", "trade-off", "cost", "benefit", "complexity", "consistency", "latency"]
            ),
        ]
    )


def make_t5_question(qid: int, project: Dict, ctx: PlanContext, follow_up: bool = False) -> QuestionPlan:
    """T5: Ownership probe (history-anchored)"""
    repo = project.get("repo")
    evidence = []
    anchor_commits = []
    
    if repo and repo in ctx.git_facts_map:
        gf = ctx.git_facts_map[repo]
        # Find fix/feature commits
        for msg in gf.commit_messages:
            if msg["classification"] in ("fix", "feature", "instead_of"):
                evidence.append({"type": "commit", "repo": repo, "commit": msg["commit"]})
                anchor_commits.append(msg)
                if len(anchor_commits) >= 2:
                    break
    
    if follow_up and anchor_commits:
        # T5_ownership template: "Walk me through how you {focus} in {project}."
        # focus should be the action, e.g. "fixed the rendering bug"
        focus = f"fixed {anchor_commits[0]['subject'][:50]}"
        template_id = "T5_ownership"
    elif anchor_commits:
        # T5_ownership_first template: "What did you build first in {project} and why did you start there?"
        # This template doesn't use {focus}
        focus = "initial implementation"
        template_id = "T5_ownership_first"
    else:
        # T5_ownership_alt template: "Which part of {project} took you the longest to write, and why?"
        focus = "the most time-consuming part"
        template_id = "T5_ownership_alt"
    
    return QuestionPlan(
        area=Area.OWNERSHIP,
        focus=focus,
        project=project["name"],
        target_level=2,
        jd_requirement_ids=[],
        template_id=template_id,
        answer_key=[
            AnswerKeyFact(
                fact_id=f"q{qid}_personal",
                text="Candidate gives personal account of their work (not just code description)",
                evidence=evidence,
                anchors=["i ", "my ", "me ", "we ", "built", "wrote", "implemented", "fixed", "debugged", "spent"]
            ),
            AnswerKeyFact(
                fact_id=f"q{qid}_specifics",
                text="Candidate provides specific details matching commit history",
                evidence=evidence,
                anchors=["commit", "change", "line", "function", "file", "module", "bug", "issue"]
            ),
        ]
    )


def make_t6_question(qid: int, project: Dict, requirement: str, ctx: PlanContext) -> QuestionPlan:
    """T6: Job fit - where does project handle requirement R?"""
    repo = project.get("repo")
    evidence = []
    
    if repo and repo in ctx.retrieval_indices:
        # Search for requirement keywords in code
        results = ctx.retrieval_indices[repo].search(requirement, top_k=3)
        for r in results:
            evidence.append({"type": "code", "repo": repo, "path": r["file"], "start_line": r["start_line"], "end_line": r["end_line"]})
    
    # Truncate requirement at word boundary for focus display
    req_short = requirement
    if len(req_short) > 80:
        req_short = req_short[:80]
        last_space = req_short.rfind(' ')
        if last_space > 60:
            req_short = req_short[:last_space]
        req_short += "..."
    
    # T6_job_fit template: "The job requires {requirement}. Where in {project} does this requirement show up, and how is it handled?"
    # The requirement is passed separately, not via focus
    return QuestionPlan(
        area=Area.JOB_FIT,
        focus=req_short,
        project=project["name"],
        target_level=2,
        jd_requirement_ids=[],
        template_id="T6_job_fit",
        answer_key=[
            AnswerKeyFact(
                fact_id=f"q{qid}_implements",
                text="Candidate explains how project implements this requirement",
                evidence=evidence,
                anchors=extract_keywords(requirement)
            ),
            AnswerKeyFact(
                fact_id=f"q{qid}_evidence",
                text="Candidate points to specific code or design that addresses requirement",
                evidence=evidence,
                anchors=["code", "implement", "handle", "support", "feature", "module", "class", "function"]
            ),
        ]
    )


def make_t7_question(qid: int, project: Dict, ctx: PlanContext) -> QuestionPlan:
    """T7: Run output question"""
    repo = project.get("repo")
    evidence = []
    
    if repo and repo in ctx.build_infos:
        build_info = ctx.build_infos[repo]
        if hasattr(build_info, 'run_output') and build_info.run_output:
            # Extract a specific output line
            lines = build_info.run_output.strip().split('\n')
            if lines:
                evidence.append({"type": "build", "repo": repo, "quote": lines[0][:120]})
    
    return QuestionPlan(
        area=Area.UNDERSTANDING,
        focus="Program output from build",
        project=project["name"],
        target_level=1,
        jd_requirement_ids=[],
        template_id="T7_run_output",
        answer_key=[
            AnswerKeyFact(
                fact_id=f"q{qid}_output",
                text="Candidate correctly describes program output",
                evidence=evidence,
                anchors=["print", "output", "log", "console", "stdout", "result"]
            ),
        ]
    )


def assign_jd_requirements(plan: QuestionPlan, jd: ParsedJD) -> List[str]:
    """Assign JD requirement IDs that this question can evidence."""
    req_ids = []
    focus_lower = plan.focus.lower()
    
    for i, req in enumerate(jd.requirements):
        req_words = set(extract_keywords(req))
        focus_words = set(extract_keywords(focus_lower))
        if req_words & focus_words:
            req_ids.append(f"R{i+1:03d}")
    
    return req_ids


def extract_keywords(text: str) -> List[str]:
    """Extract meaningful keywords."""
    stopwords = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as', 'is', 'was', 'were', 'been', 'be', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could', 'should', 'may', 'might', 'must', 'can', 'i', 'you', 'he', 'she', 'it', 'we', 'they', 'my', 'your', 'his', 'her', 'its', 'our', 'their', 'this', 'that', 'these', 'those', 'how', 'what', 'why', 'when', 'where', 'which', 'who'}
    words = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b', text.lower())
    return [w for w in words if w not in stopwords and len(w) > 2]


import re