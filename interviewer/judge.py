"""Answer grading: deterministic checks + constrained LLM entailment."""

from __future__ import annotations
import re
import json
from dataclasses import dataclass
from typing import List, Dict, Optional, Any, Tuple
from interviewer.types import (
    AnswerKeyFact, Judgment, Evidence, TurnRecord, Area,
    make_answer_evidence, make_code_evidence
)
from interviewer.trust import sanitize_injection, detect_injection
from interviewer.llm.runtime import LLMJudge, get_llm_judge
from interviewer.evidence import validate_evidence


# Heuristic thresholds
H6_PASS_COVERAGE = 0.60
H6_PARTIAL_COVERAGE = 0.30
H8_MIN_GROUNDED_TOKENS = 1


@dataclass
class GradeResult:
    judgments: List[Judgment]
    coverage_ratio: float
    contradictions: List[str]
    grounded_tokens: int
    assessment: str
    follow_up: Optional[str]
    evidence: List[Evidence]


def grade_answer(
    turn: int,
    question: str,
    answer: str,
    answer_key: List[AnswerKeyFact],
    retrieval_index: Any = None,
    use_llm: bool = True,
) -> GradeResult:
    """Grade an answer against the answer key."""
    
    # 1. Injection filter
    clean_answer, injection_hits = sanitize_injection(answer)
    injection_evidence = []
    if injection_hits:
        injection_evidence.append(make_answer_evidence(turn, f"[INJECTION DETECTED: {', '.join(h.pattern_name for h in injection_hits)}]"))
    
    # 2. Deterministic extraction: identifiers, numbers, files, quoted strings
    grounded_tokens = extract_grounded_tokens(clean_answer, retrieval_index)
    
    # 3. LLM entailment check (constrained)
    llm_labels = {}
    llm_claims = []
    
    if use_llm and answer_key:
        try:
            llm_judge = get_llm_judge()
            if llm_judge and llm_judge.is_available():
                llm_labels, llm_claims = llm_judge.judge(question, clean_answer, answer_key)
        except Exception:
            pass  # Fall through to deterministic
    
    # 4. Deterministic fallback / guard
    judgments = []
    for fact in answer_key:
        fact_id = fact.fact_id
        
        # Get LLM label if available
        label = llm_labels.get(fact_id, "absent")
        
        # Guard: verify labels with deterministic checks
        label = guard_label(label, fact, clean_answer, grounded_tokens, retrieval_index)
        
        # Collect evidence
        evidence = []
        answer_quotes = []
        
        if label in ("present", "partial"):
            # Find supporting quotes in answer
            quotes = find_supporting_quotes(clean_answer, fact.anchors)
            answer_quotes = quotes[:3]
            if quotes:
                evidence.append(make_answer_evidence(turn, quotes[0]))
        
        if label == "contradicted":
            # Find contradicting code evidence
            code_ev = find_contradicting_code(fact, retrieval_index)
            if code_ev:
                evidence.extend(code_ev)
        
        # Add fact's original evidence
        evidence.extend(fact.evidence)
        
        judgments.append(Judgment(
            fact_id=fact_id,
            label=label,
            answer_quotes=answer_quotes,
            code_evidence=[e for e in evidence if e.get("type") == "code"]
        ))
    
    # 5. Compute coverage
    covered = sum(1 for j in judgments if j.label in ("present", "partial"))
    total = len(judgments) if judgments else 1
    coverage_ratio = covered / total
    
    # 6. Collect contradictions
    contradictions = []
    for j in judgments:
        if j.label == "contradicted":
            contradictions.append(j.fact_id)
    
    # 7. Generate assessment text
    assessment = generate_assessment(judgments, coverage_ratio, contradictions)
    
    # 8. Determine follow-up
    follow_up = determine_follow_up(judgments, coverage_ratio, plan_area=None)
    
    # 9. Combine evidence
    all_evidence = injection_evidence.copy()
    for j in judgments:
        all_evidence.extend([e for e in j.code_evidence])
        if j.answer_quotes:
            all_evidence.append(make_answer_evidence(turn, j.answer_quotes[0]))
    
    return GradeResult(
        judgments=judgments,
        coverage_ratio=coverage_ratio,
        contradictions=contradictions,
        grounded_tokens=grounded_tokens,
        assessment=assessment,
        follow_up=follow_up,
        evidence=all_evidence,
    )


def extract_grounded_tokens(answer: str, retrieval_index: Any) -> int:
    """Count code-grounded tokens in answer (identifiers that exist in repo)."""
    if not retrieval_index:
        return 0
    
    # Extract identifiers from answer
    identifiers = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b', answer)
    count = 0
    for ident in set(identifiers):
        if retrieval_index.identifiers.lookup(ident):
            count += 1
    return count


def find_supporting_quotes(answer: str, anchors: List[str]) -> List[str]:
    """Find quotes in answer that overlap with anchors."""
    quotes = []
    answer_lower = answer.lower()
    
    for anchor in anchors:
        anchor_lower = anchor.lower()
        if anchor_lower in answer_lower:
            # Find surrounding context (up to 100 chars)
            idx = answer_lower.index(anchor_lower)
            start = max(0, idx - 50)
            end = min(len(answer), idx + len(anchor) + 50)
            quote = answer[start:end].strip()
            if quote and quote not in quotes:
                quotes.append(quote)
    
    return quotes


def find_contradicting_code(fact: AnswerKeyFact, retrieval_index: Any) -> List[Evidence]:
    """Find code that contradicts the fact (D3: needs anchor + contradicting snippet)."""
    # This is a placeholder - in practice would need more sophisticated logic
    # For now, return empty - contradictions mainly from LLM with guard
    return []


def guard_label(
    label: str,
    fact: AnswerKeyFact,
    answer: str,
    grounded_tokens: int,
    retrieval_index: Any
) -> str:
    """Guard: verify LLM label with deterministic checks."""
    if label == "present" or label == "partial":
        # Must have at least one grounded token or anchor match
        if grounded_tokens == 0 and not any(a.lower() in answer.lower() for a in fact.anchors):
            return "absent"
    
    elif label == "contradicted":
        # D3: Must have anchor + contradicting snippet
        # For now, downgrade unless we have strong evidence
        has_anchor = any(a.lower() in answer.lower() for a in fact.anchors)
        if not has_anchor:
            return "absent"  # Can't contradict if no specific claim made
    
    return label


def generate_assessment(judgments: List[Judgment], coverage: float, contradictions: List[str]) -> str:
    """Generate assessment text from judgments."""
    covered_facts = [j.fact_id for j in judgments if j.label in ("present", "partial")]
    missing_facts = [j.fact_id for j in judgments if j.label == "absent"]
    contradicted_facts = [j.fact_id for j in judgments if j.label == "contradicted"]
    
    parts = []
    if covered_facts:
        parts.append(f"Covered: {', '.join(covered_facts)}")
    if missing_facts:
        parts.append(f"Missing: {', '.join(missing_facts)}")
    if contradicted_facts:
        parts.append(f"Contradicted: {', '.join(contradicted_facts)}")
    
    parts.append(f"Coverage: {coverage:.0%}")
    return ". ".join(parts)


def determine_follow_up(judgments: List[Judgment], coverage: float, plan_area: Optional[Area] = None) -> Optional[str]:
    """Determine follow-up question based on gaps."""
    if coverage >= H6_PASS_COVERAGE:
        return None
    
    # Find uncovered facts with anchors
    gaps = []
    for j in judgments:
        if j.label in ("absent", "partial"):
            gaps.append(j.fact_id)
    
    if not gaps:
        return None
    
    # Return a generic follow-up hint (actual question generated in questions.py)
    return f"Follow up on: {', '.join(gaps[:2])}"


# LLM Judge wrapper
class LLMJudge:
    """Constrained LLM judge for entailment."""
    
    def __init__(self):
        self.runtime = None
        self._init_runtime()
    
    def _init_runtime(self):
        try:
            from interviewer.llm.runtime import get_llm_runtime
            self.runtime = get_llm_runtime()
        except Exception:
            self.runtime = None
    
    def is_available(self) -> bool:
        return self.runtime is not None and self.runtime.is_ready()
    
    def judge(self, question: str, answer: str, answer_key: List[AnswerKeyFact]) -> Tuple[Dict[str, str], List[Dict]]:
        """Run constrained LLM entailment check."""
        if not self.is_available():
            return {}, []
        
        # Build prompt with answer key
        facts_json = json.dumps([
            {"fact_id": f.fact_id, "text": f.text, "anchors": f.anchors}
            for f in answer_key
        ], separators=(',', ':'))
        
        prompt = f"""Question: {question}
Answer: {answer}

Answer key facts:
{facts_json}

For each fact, output JSON with: fact_id, label (present|partial|absent|contradicted), and any claims the answer makes with anchor identifiers.
Only output valid JSON matching the grammar."""

        try:
            result = self.runtime.generate_constrained(prompt, "judge_grammar")
            if result:
                data = json.loads(result)
                labels = {item["fact_id"]: item["label"] for item in data.get("judgments", [])}
                claims = data.get("claims", [])
                return labels, claims
        except Exception:
            pass
        
        return {}, []


def get_llm_judge() -> Optional[LLMJudge]:
    """Get singleton LLM judge."""
    if not hasattr(get_llm_judge, "_instance"):
        get_llm_judge._instance = LLMJudge()
    return get_llm_judge._instance