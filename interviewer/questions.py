"""Question templates and instantiation with answer keys."""

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Dict, Optional, Any
from interviewer.types import QuestionPlan, AnswerKeyFact, Area
from interviewer.plan import TEMPLATE_FAMILIES, cap_question


@dataclass
class QuestionTemplate:
    """Template for generating questions."""
    template_id: str
    area: Area
    target_level: int
    pattern: str  # With {project}, {focus}, {requirement} placeholders
    answer_key_template: List[Dict[str, Any]]


# Fixed templates (D12: deterministic first, LLM only for phrasing)
# Each template is a complete natural sentence with slots only for names/anchors
TEMPLATES = {
    "T1_what": QuestionTemplate(
        template_id="T1_what",
        area=Area.UNDERSTANDING,
        target_level=1,
        pattern="In a few sentences, what does {project} do?",
        answer_key_template=[
            {"fact_id": "purpose", "text": "Candidate describes the project's main purpose", "anchors": ["purpose", "function", "does", "project"]},
            {"fact_id": "entrypoint", "text": "Candidate identifies main entrypoint", "anchors": ["main", "entry", "start", "run"]},
        ]
    ),
    "T1_what_alt": QuestionTemplate(
        template_id="T1_what_alt",
        area=Area.UNDERSTANDING,
        target_level=1,
        pattern="What is the main purpose of {project}?",
        answer_key_template=[
            {"fact_id": "purpose", "text": "Candidate describes the project's main purpose", "anchors": ["purpose", "function", "does", "project"]},
        ]
    ),
    "T2_how": QuestionTemplate(
        template_id="T2_how",
        area=Area.UNDERSTANDING,
        target_level=2,
        pattern="Walk me through the core flow of {project} from input to output, step by step?",
        answer_key_template=[
            {"fact_id": "flow", "text": "Candidate traces data/control flow", "anchors": ["flow", "process", "handle", "call", "function", "step"]},
            {"fact_id": "components", "text": "Candidate names key modules/functions", "anchors": ["module", "function", "class", "component"]},
        ]
    ),
    "T2_how_alt": QuestionTemplate(
        template_id="T2_how_alt",
        area=Area.UNDERSTANDING,
        target_level=2,
        pattern="How does {project} handle {focus} internally?",
        answer_key_template=[
            {"fact_id": "flow", "text": "Candidate traces data/control flow", "anchors": ["flow", "process", "handle", "call", "function", "step"]},
        ]
    ),
    "T3_why": QuestionTemplate(
        template_id="T3_why",
        area=Area.DESIGN_REASONING,
        target_level=3,
        pattern="Why did you choose {focus} in {project} instead of the alternative? What was the trade-off?",
        answer_key_template=[
            {"fact_id": "tradeoff", "text": "Candidate explains a trade-off and alternative", "anchors": ["tradeoff", "trade-off", "instead", "alternative", "chose", "decided", "because", "reason"]},
            {"fact_id": "history", "text": "Candidate references commit history or design evolution", "anchors": ["commit", "changed", "refactor", "rewrite", "switched", "replaced"]},
        ]
    ),
    "T3_why_alt": QuestionTemplate(
        template_id="T3_why_alt",
        area=Area.DESIGN_REASONING,
        target_level=3,
        pattern="What was the reasoning behind {focus} in {project}?",
        answer_key_template=[
            {"fact_id": "tradeoff", "text": "Candidate explains a trade-off and alternative", "anchors": ["tradeoff", "trade-off", "instead", "alternative", "chose", "decided", "because", "reason"]},
        ]
    ),
    "T4_adapt": QuestionTemplate(
        template_id="T4_adapt",
        area=Area.DESIGN_REASONING,
        target_level=4,
        pattern="If {focus} became a requirement for {project}, what would you need to change?",
        answer_key_template=[
            {"fact_id": "bottleneck", "text": "Candidate identifies current bottleneck", "anchors": ["bottleneck", "limit", "scale", "performance", "memory", "cpu", "io"]},
            {"fact_id": "changes", "text": "Candidate describes specific changes needed", "anchors": ["change", "modify", "refactor", "replace", "add", "new", "implement"]},
            {"fact_id": "tradeoff", "text": "Candidate explains trade-offs of changes", "anchors": ["tradeoff", "trade-off", "cost", "benefit", "complexity"]},
        ]
    ),
    "T5_ownership": QuestionTemplate(
        template_id="T5_ownership",
        area=Area.OWNERSHIP,
        target_level=2,
        pattern="Walk me through how you {focus} in {project}.",
        answer_key_template=[
            {"fact_id": "personal", "text": "Candidate gives personal account", "anchors": ["i ", "my ", "me ", "we ", "built", "wrote", "implemented", "fixed", "debugged"]},
            {"fact_id": "specifics", "text": "Candidate provides specifics matching history", "anchors": ["commit", "change", "line", "function", "file", "module", "bug"]},
        ]
    ),
    "T5_ownership_alt": QuestionTemplate(
        template_id="T5_ownership_alt",
        area=Area.OWNERSHIP,
        target_level=2,
        pattern="Which part of {project} took you the longest to write, and why?",
        answer_key_template=[
            {"fact_id": "personal", "text": "Candidate gives personal account", "anchors": ["i ", "my ", "me ", "we ", "built", "wrote", "implemented", "fixed", "spent", "time"]},
            {"fact_id": "specifics", "text": "Candidate provides specifics matching history", "anchors": ["commit", "change", "line", "function", "file", "module", "hard", "difficult"]},
        ]
    ),
    "T5_ownership_first": QuestionTemplate(
        template_id="T5_ownership_first",
        area=Area.OWNERSHIP,
        target_level=2,
        pattern="What did you build first in {project} and why did you start there?",
        answer_key_template=[
            {"fact_id": "personal", "text": "Candidate gives personal account", "anchors": ["i ", "my ", "me ", "first", "started", "began", "initial"]},
            {"fact_id": "specifics", "text": "Candidate provides specifics matching early commits", "anchors": ["commit", "initial", "first", "setup", "scaffold", "foundation"]},
        ]
    ),
    "T6_job_fit": QuestionTemplate(
        template_id="T6_job_fit",
        area=Area.JOB_FIT,
        target_level=2,
        pattern="The job requires {requirement}. Where in {project} does this requirement show up, and how is it handled?",
        answer_key_template=[
            {"fact_id": "implements", "text": "Candidate explains how project implements requirement", "anchors": []},  # Filled dynamically
            {"fact_id": "evidence", "text": "Candidate points to specific code/design", "anchors": ["code", "implement", "handle", "support", "feature", "module"]},
        ]
    ),
    "T7_run_output": QuestionTemplate(
        template_id="T7_run_output",
        area=Area.UNDERSTANDING,
        target_level=1,
        pattern="When you run {project}, what output does it produce?",
        answer_key_template=[
            {"fact_id": "output", "text": "Candidate correctly describes program output", "anchors": ["print", "output", "log", "console", "stdout", "result"]},
        ]
    ),
}


def instantiate_question(plan: QuestionPlan, llm_phrase: bool = False) -> tuple[str, List[AnswerKeyFact]]:
    """Instantiate a question from a plan, optionally using LLM for phrasing."""
    template = TEMPLATES.get(plan.template_id)
    if not template:
        # Fallback generic question
        question = cap_question(f"Tell me about {plan.focus} in {plan.project}.")
        answer_key = [
            AnswerKeyFact(
                fact_id=f"{plan.template_id}_main",
                text=f"Candidate addresses {plan.focus}",
                evidence=[],
                anchors=extract_anchors(plan.focus)
            )
        ]
        return question, answer_key
    
    # Build question from template
    # For T6_job_fit, the template uses {requirement} not {focus}
    # The plan.focus contains the requirement text (possibly truncated)
    if plan.template_id == "T6_job_fit":
        requirement_text = plan.focus.rstrip('. ')
        focus_text = ""  # Not used in T6 template
    else:
        requirement_text = "the requirement"
        focus_text = plan.focus
    
    question = template.pattern.format(
        project=plan.project,
        focus=focus_text,
        requirement=requirement_text
    )
    
    # Cap question length at word boundary
    question = cap_question(question)
    
    # Build answer key facts
    answer_key = []
    for ak in template.answer_key_template:
        anchors = ak["anchors"]
        if not anchors and plan.jd_requirement_ids:
            # For T6, use requirement keywords from focus
            anchors = extract_anchors(plan.focus)
        
        answer_key.append(AnswerKeyFact(
            fact_id=f"{plan.template_id}_{ak['fact_id']}",
            text=ak["text"],
            evidence=[],  # Filled by plan
            anchors=anchors
        ))
    
    # LLM rephrasing would go here (D12: constrained to one line, must keep anchors)
    # For now, use deterministic template
    
    return question, answer_key


def extract_anchors(text: str) -> List[str]:
    """Extract anchor keywords from text."""
    stopwords = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as', 'is', 'was', 'were', 'been', 'be', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could', 'should', 'may', 'might', 'must', 'can', 'i', 'you', 'he', 'she', 'it', 'we', 'they', 'my', 'your', 'his', 'her', 'its', 'our', 'their', 'this', 'that', 'these', 'those', 'how', 'what', 'why', 'when', 'where', 'which', 'who', 'does', 'do', 'did'}
    words = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b', text.lower())
    return [w for w in words if w not in stopwords and len(w) > 2]


import re


def generate_follow_up(previous_question: str, previous_answer: str, plan: QuestionPlan, coverage_gaps: List[str]) -> Optional[str]:
    """Generate follow-up question based on coverage gaps."""
    if not coverage_gaps:
        return None
    
    # Create a deeper question about the same topic
    gap_text = ", ".join(coverage_gaps[:2])
    
    templates = {
        Area.UNDERSTANDING: f"Can you elaborate on {gap_text} in {plan.project}?",
        Area.DESIGN_REASONING: f"Why specifically {gap_text} in {plan.project}?",
        Area.OWNERSHIP: f"What was your role in {gap_text} for {plan.project}?",
        Area.JOB_FIT: f"How exactly does {plan.project} handle {gap_text}?",
    }
    
    return templates.get(plan.area, f"Tell me more about {gap_text} in {plan.project}.")