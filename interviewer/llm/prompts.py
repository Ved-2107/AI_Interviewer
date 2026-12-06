"""All prompt templates in one place."""

JUDGE_PROMPT = """You are an expert interviewer evaluating a candidate's answer.

Question: {question}

Candidate's answer: {answer}

Expected facts to check (each has a fact_id, description, and anchor keywords):
{facts_json}

For each fact, determine if the candidate's answer shows the fact is:
- "present": clearly covered with specific details matching anchors
- "partial": mentioned but lacks detail or specificity
- "absent": not mentioned at all
- "contradicted": answer makes a specific claim that conflicts with known code/history (requires specific anchor in answer AND known contradiction)

Also extract any specific claims the answer makes with their anchor identifiers (function names, file names, numbers, etc.).

Output ONLY valid JSON matching the grammar. No extra text."""


PHRASE_PROMPT = """Rephrase this interview question to be clear and natural, keeping it to ONE LINE (max 200 chars). You MUST include these anchor terms verbatim: {anchors}

Original: {question}

Output ONLY valid JSON with a "question" field. No extra text."""


VERDICT_PROMPT = """You are evaluating authorship of a software project.

Evidence summary:
- Verified claims: {verified_count}
- Contradicted claims: {contradicted_count}
- Ownership probes passed: {ownership_passed}
- Ownership probes contradicted: {ownership_contradicted}
- Code authorship share: {authorship_share:.1%}
- Identity resolved: {identity_resolved}

Based on this evidence, the verdict should be one of: "Author", "Not Author", "Inconclusive".

Rules:
- "Not Author" requires >= 2 independent code-anchored contradictions on claimed-own parts
- "Author" requires resolved identity OR consistent answers + verified claims + >= 1 passed ownership probe
- Default: "Inconclusive"

Output ONLY the verdict word. No extra text."""


def build_judge_prompt(question: str, answer: str, facts: list) -> str:
    import json
    facts_json = json.dumps(facts, separators=(',', ':'))
    return JUDGE_PROMPT.format(question=question, answer=answer, facts_json=facts_json)


def build_phrase_prompt(question: str, anchors: list) -> str:
    anchors_str = ", ".join(anchors)
    return PHRASE_PROMPT.format(question=question, anchors=anchors_str)


def build_verdict_prompt(evidence: dict) -> str:
    return VERDICT_PROMPT.format(**evidence)