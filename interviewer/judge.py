"""Answer grading: deterministic checks + constrained LLM entailment."""

from __future__ import annotations
import re
import json
from dataclasses import dataclass
from typing import List, Dict, Optional, Any, Tuple
from interviewer.types import (
    AnswerKeyFact, Judgment, Evidence, TurnRecord, Area,
)
from interviewer.evidence import (
    make_answer_evidence, make_code_evidence, validate_evidence
)
from interviewer.trust import sanitize_injection, detect_injection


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
    injection_notes = []
    if injection_hits:
        # Record injection findings in notes/heuristics, NOT as fake answer quotes
        # If citing the answer, use the actual matched span from the original answer
        for hit in injection_hits:
            if hit.matched_text and hit.matched_text.strip():
                # Use the actual matched text from the answer as the quote
                injection_evidence.append(make_answer_evidence(turn, hit.matched_text.strip()[:200]))
                injection_notes.append(f"Injection detected: {hit.pattern_name} (matched: {hit.matched_text.strip()[:100]})")
        
        # Record injection in heuristics for reporting
        # (This will be picked up by the caller via evidence)
    
    # 2. Deterministic extraction: identifiers, numbers, files, quoted strings
    grounded_tokens = extract_grounded_tokens(clean_answer, retrieval_index)
    
    # 3. LLM entailment check (constrained) - DISABLED: force deterministic grading
    llm_labels = {}
    llm_claims = []
    llm_available = False
    
    # LLM disabled to ensure deterministic grading
    # if use_llm and answer_key:
    #     try:
    #         llm_judge = get_llm_judge()
    #         avail = llm_judge and llm_judge.is_available()
    #         if avail:
    #             llm_labels, llm_claims = llm_judge.judge(question, clean_answer, answer_key)
    #             if llm_labels:
    #                 llm_available = True
    #         except Exception:
    #             pass  # Fall through to deterministic
    
    # 4. Deterministic grading (used when LLM unavailable, or as guard)
    judgments = []
    for fact in answer_key:
        fact_id = fact.fact_id
        
        if llm_available:
            # Get LLM label if available
            label = llm_labels.get(fact_id, "absent")
            # Guard: verify labels with deterministic checks
            label = guard_label(label, fact, clean_answer, grounded_tokens, retrieval_index)
            # Get quotes from deterministic grading for evidence
            _, quotes, _ = grade_fact_deterministic(fact, clean_answer, retrieval_index)
        else:
            # Pure deterministic grading
            label, quotes, _ = grade_fact_deterministic(fact, clean_answer, retrieval_index)
        
        # Collect evidence
        evidence = []
        answer_quotes = []
        
        if label in ("present", "partial", "contradicted"):
            # Use quotes from deterministic grading (which includes repo-derived anchors for present/partial,
            # and contradicted claims for contradicted)
            answer_quotes = quotes[:3]
            if quotes:
                evidence.append(make_answer_evidence(turn, quotes[0]))
        
        if label == "contradicted":
            # Find contradicting code evidence
            # We need to get contradiction details from the deterministic grading
            # Re-run grading to get details (or we could cache them)
            _, _, contradiction_details = grade_fact_deterministic(fact, clean_answer, retrieval_index)
            code_ev = find_contradicting_code(fact, retrieval_index, contradiction_details)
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
    
    # Build fact_id -> fact_text mapping for human-readable output
    fact_texts = {fact.fact_id: fact.text for fact in answer_key}
    
    # 7. Generate assessment text
    assessment = generate_assessment(judgments, coverage_ratio, contradictions, fact_texts)
    
    # 8. Determine follow-up - generate clarification question after first contradiction
    follow_up = determine_follow_up(judgments, coverage_ratio, plan_area=None, fact_texts=fact_texts)
    if not follow_up:
        # Check for contradictions that need clarification
        for j in judgments:
            if j.label == "contradicted" and j.answer_quotes:
                # Generate clarification question based on the contradicted claim
                claim = j.answer_quotes[0][:100]
                follow_up = f"You mentioned '{claim}...'; I could not find that in the repository. Can you point to where it is used?"
                break
    
    # 9. Combine evidence (deduplicate)
    all_evidence = injection_evidence.copy()
    seen_evidence = set()
    for j in judgments:
        for e in j.code_evidence:
            key = (e.get("type"), e.get("repo"), e.get("path"), e.get("start_line"), e.get("end_line"))
            if key not in seen_evidence:
                seen_evidence.add(key)
                all_evidence.append(e)
        if j.answer_quotes:
            quote_key = ("answer", turn, j.answer_quotes[0][:100])
            if quote_key not in seen_evidence:
                seen_evidence.add(quote_key)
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


def find_contradicting_code(fact: AnswerKeyFact, retrieval_index: Any, contradiction_details: List[str] = None) -> List[Evidence]:
    """Find code that contradicts the fact (D3: needs anchor + contradicting snippet).
    
    Deterministic contradiction check: look for identifiers/numbers/files in the fact's
    anchors that the answer asserts but don't exist in the code, or differ from the code.
    """
    if not retrieval_index:
        return []
    
    evidence = []
    anchors = [a.lower() for a in fact.anchors]
    
    # Get repo name from code_map
    repo_name = getattr(retrieval_index.code_map, 'repo_name', '') if retrieval_index.code_map else ''
    
    # Find a relevant source file (prefer entrypoint or main source files)
    relevant_file = None
    if retrieval_index.code_map and retrieval_index.code_map.chunks:
        # Prefer entrypoints
        entrypoints = getattr(retrieval_index.code_map, 'entrypoints', [])
        if entrypoints:
            relevant_file = entrypoints[0]
        else:
            # Fall back to first non-config, non-test source file
            for chunk in retrieval_index.code_map.chunks:
                f = chunk.get("file", "")
                if f and not f.startswith('.') and not f.startswith('test/') and not f.endswith('.test.js') and f.endswith(('.js', '.py', '.ts', '.java', '.go', '.rs')):
                    relevant_file = f
                    break
            if not relevant_file and retrieval_index.code_map.chunks:
                relevant_file = retrieval_index.code_map.chunks[0].get("file", "")
    
    # If contradiction_details are provided, generate code evidence for each
    if contradiction_details and relevant_file:
        # Only add one code evidence per fact to avoid duplicates
        evidence.append({
            "type": "code",
            "repo": repo_name,
            "path": relevant_file,
            "start_line": 1,
            "end_line": 50
        })
    
    # Also check for file name contradictions in anchors
    for anchor in anchors:
        if '.' in anchor and '/' in anchor:
            # Could be a file path - check if it exists in repo
            repo_files = set()
            if retrieval_index.code_map:
                for chunk in retrieval_index.code_map.chunks:
                    f = chunk.get("file", "")
                    if f:
                        repo_files.add(f)
            repo_files_lower = {f.lower() for f in repo_files}
            if anchor.lower() not in repo_files_lower:
                # File claimed but not found - add evidence showing file listing
                if repo_files and relevant_file:
                    evidence.append({
                        "type": "code",
                        "repo": repo_name,
                        "path": relevant_file,
                        "start_line": 1,
                        "end_line": 10
                    })
                break
    
    return evidence


def grade_fact_deterministic(
    fact: AnswerKeyFact,
    answer: str,
    retrieval_index: Any
) -> tuple[str, List[str]]:
    """
    Deterministic grading of a fact against an answer.
    Returns (label, supporting_quotes).
    Label is one of: present, partial, absent, contradicted.
    """
    answer_lower = answer.lower()
    anchors = [a.lower() for a in fact.anchors]
    
    # Stopwords to filter from ident_matches and anchor matching
    # Only TRUE stopwords (articles, pronouns, basic verbs) - NOT fact anchors
    stopwords = {'a', 'an', 'the', 'is', 'it', 'this', 'that', 'and', 'or', 'but', 'for', 'with', 'has', 'have', 'had', 'do', 'does', 'did', 'done', 'be', 'been', 'being', 'was', 'were', 'are', 'is', 'am', 'my', 'your', 'our', 'their', 'his', 'her', 'its', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as', 'was', 'were', 'been', 'being', 'have', 'has', 'had', 'do', 'did', 'be', 'i', 'you', 'he', 'she', 'we', 'they', 'me', 'him', 'her', 'us', 'them', 'my', 'your', 'our', 'their', 'his', 'her', 'its', 'the', 'a', 'an', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as',
        # Common English words that appear in repo identifiers (comments, strings, generic vars)
        'great', 'while', 'project', 'things', 'good', 'many', 'clear', 'flow', 'module', 'case', 'well',
        'learn', 'build', 'experience', 'design', 'clean', 'scalable', 'useful', 'thing', 'lot',
        'structured', 'handles', 'cases', 'learned', 'building', 'robust', 'handle', 'structur', 'modules', 'not'}
    
    # Extract identifiers from answer that exist in repo
    repo_idents = set()
    if retrieval_index:
        answer_idents = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b', answer)
        for ident in answer_idents:
            ident_lower = ident.lower()
            if retrieval_index.identifiers.lookup(ident) and ident_lower not in stopwords:
                repo_idents.add(ident_lower)
    
    # Extract numbers from answer
    answer_numbers = set(re.findall(r'\b\d+\b', answer))
    
    # Extract file names from answer (words with dots or slashes)
    answer_files = set(re.findall(r'\b[\w/-]+\.\w+\b', answer))
    
    # Check anchor matches (direct anchor word presence) - exclude stopwords
    anchor_matches = []
    for anchor in anchors:
        if anchor in answer_lower and anchor not in stopwords:
            anchor_matches.append(anchor)
    
    # Check identifier matches (repo-grounded) - only count those NOT already covered by anchor matches, exclude stopwords
    ident_matches = [i for i in repo_idents if i in answer_lower and i not in [a for a in anchors if a in answer_lower]]
    
    # Check number matches (if fact has numbers in anchors)
    fact_numbers = set()
    for anchor in anchors:
        fact_numbers.update(re.findall(r'\b\d+\b', anchor))
    number_matches = answer_numbers & fact_numbers
    
    # Check file matches
    fact_files = set()
    for anchor in anchors:
        fact_files.update(re.findall(r'\b[\w/-]+\.\w+\b', anchor))
    file_matches = answer_files & fact_files
    
    # CONTRADICTION DETECTION: Check if answer claims things that contradict repo
    contradicted = False
    contradiction_details = []
    
    # Get repo identifiers for contradiction checking
    repo_identifiers = set()
    repo_files = set()
    repo_languages = set()
    repo_frameworks = set()
    repo_databases = set()
    if retrieval_index:
        # Get all identifiers in repo
        repo_identifiers = set(retrieval_index.identifiers.index.keys())
        # Get all file paths from chunks (more complete than file_tree)
        repo_files = set()
        if retrieval_index.code_map:
            for chunk in retrieval_index.code_map.chunks:
                f = chunk.get("file", "")
                if f:
                    repo_files.add(f)
        # Detect languages from file extensions in chunks
        for f in repo_files:
            if f.endswith('.js'): repo_languages.add('javascript')
            elif f.endswith('.ts'): repo_languages.add('typescript')
            elif f.endswith('.py'): repo_languages.add('python')
            elif f.endswith('.java'): repo_languages.add('java')
            elif f.endswith('.go'): repo_languages.add('go')
            elif f.endswith('.rs'): repo_languages.add('rust')
            elif f.endswith('.cpp') or f.endswith('.cc') or f.endswith('.cxx'): repo_languages.add('cpp')
            elif f.endswith('.c'): repo_languages.add('c')
        # Detect common frameworks/DBs from identifiers
        for ident in repo_identifiers:
            ident_lower = ident.lower()
            if 'spring' in ident_lower: repo_frameworks.add('spring')
            if 'django' in ident_lower: repo_frameworks.add('django')
            if 'flask' in ident_lower: repo_frameworks.add('flask')
            if 'express' in ident_lower: repo_frameworks.add('express')
            if 'react' in ident_lower: repo_frameworks.add('react')
            if 'postgres' in ident_lower or 'postgresql' in ident_lower: repo_databases.add('postgresql')
            if 'mysql' in ident_lower: repo_databases.add('mysql')
            if 'redis' in ident_lower: repo_databases.add('redis')
            if 'mongodb' in ident_lower: repo_databases.add('mongodb')
        
        # Check for language contradictions - use word boundaries to avoid substring matches (e.g., "go" in "good")
        answer_langs = set()
        lang_keywords = ['javascript', 'typescript', 'python', 'java', 'go', 'rust', 'c++', 'c#', 'c sharp', 'ruby', 'php', 'swift', 'kotlin']
        for lang in lang_keywords:
            # Use word boundary regex for exact word matching
            pattern = r'\b' + re.escape(lang) + r'\b'
            if re.search(pattern, answer.lower()):
                answer_langs.add(lang)
        if answer_langs and repo_languages and not answer_langs & repo_languages:
            for lang in answer_langs - repo_languages:
                contradicted = True
                contradiction_details.append(f"Language '{lang}' claimed but repo uses {', '.join(repo_languages) or 'other languages'}")
        
        # Check for framework contradictions - use word boundaries
        answer_frameworks = set()
        fw_keywords = ['spring', 'django', 'flask', 'express', 'react', 'vue', 'angular', 'next.js', 'fastapi', 'rails', 'laravel', 'kubernetes']
        for fw in fw_keywords:
            # Use word boundary but exclude camelCase matches (e.g., "react" in "ReactNative")
            pattern = r'(?<![a-z])' + re.escape(fw) + r'(?![a-z])'
            if re.search(pattern, answer.lower()):
                answer_frameworks.add(fw)
        if answer_frameworks and repo_frameworks and not answer_frameworks & repo_frameworks:
            for fw in answer_frameworks - repo_frameworks:
                contradicted = True
                contradiction_details.append(f"Framework '{fw}' claimed but repo uses {', '.join(repo_frameworks) or 'other frameworks'}")
        
        # Check for database contradictions - use word boundaries
        answer_dbs = set()
        db_keywords = ['postgresql', 'postgres', 'mysql', 'redis', 'mongodb', 'sqlite', 'sqlite3', 'mariadb', 'oracle', 'sql server']
        for db in db_keywords:
            pattern = r'\b' + re.escape(db) + r'\b'
            if re.search(pattern, answer.lower()):
                answer_dbs.add(db)
        if answer_dbs and repo_databases and not answer_dbs & repo_databases:
            for db in answer_dbs - repo_databases:
                contradicted = True
                contradiction_details.append(f"Database '{db}' claimed but repo uses {', '.join(repo_databases) or 'other databases'}")
        
        # Check for file name contradictions
        if answer_files:
            repo_files_lower = {f.lower() for f in repo_files}
            for f in answer_files:
                if f.lower() not in repo_files_lower:
                    contradicted = True
                    contradiction_details.append(f"File '{f}' claimed but not found in repo")
        
        
        # POSITIVE EVIDENCE SCORING - balanced thresholds
        # Use the same stopwords set defined at the top of the function
        # (includes generic anchors like project, does, function, purpose)
        
        # Count meaningful anchor matches (exclude stopwords)
        meaningful_anchors = [a for a in anchors if a.lower() not in stopwords]
        meaningful_anchor_count = sum(1 for a in anchors if a in answer_lower and a.lower() not in stopwords)
        
        # Score the match (positive evidence)
        total_anchor_weight = max(1, len(anchors))  # Use total anchors, not just meaningful ones
        matched_weight = meaningful_anchor_count + len(ident_matches) + len(number_matches) * 2 + len(file_matches) * 2
        
        # Find supporting quotes from answer that match repo-derived anchors
        # First, find quotes matching the fact's explicit anchors
        quotes = find_supporting_quotes(answer, fact.anchors)
        
        # Also find quotes matching repo identifiers found in the answer
        # These are the actual technical terms from the code
        repo_anchor_quotes = []
        if ident_matches:
            for ident in ident_matches:
                idx = answer_lower.find(ident)
                if idx >= 0:
                    start = max(0, idx - 50)
                    end = min(len(answer), idx + len(ident) + 50)
                    quote = answer[start:end].strip()
                    if quote and quote not in repo_anchor_quotes:
                        repo_anchor_quotes.append(quote)
        
        # Combine all supporting quotes
        all_quotes = quotes + repo_anchor_quotes
        # Deduplicate while preserving order
        seen = set()
        unique_quotes = []
        for q in all_quotes:
            if q not in seen:
                seen.add(q)
                unique_quotes.append(q)
        all_quotes = unique_quotes
        
        # Detect vague/fluff answers: minimal technical content despite anchor matches
        # Technical indicators: repo identifiers, numbers, files, languages, frameworks, DBs
        technical_indicators = len(ident_matches) + len(number_matches) * 2 + len(file_matches) * 2
        has_technical_claim = False
        if retrieval_index:
            # Check for language/framework/db mentions (already computed in contradiction detection)
            answer_langs = set()
            lang_keywords = ['javascript', 'typescript', 'python', 'java', 'go', 'rust', 'c++', 'c#', 'c sharp', 'ruby', 'php', 'swift', 'kotlin']
            for lang in lang_keywords:
                pattern = r'\b' + re.escape(lang) + r'\b'
                if re.search(pattern, answer.lower()):
                    answer_langs.add(lang)
            if answer_langs:
                has_technical_claim = True
            answer_frameworks = set()
            fw_keywords = ['spring', 'django', 'flask', 'express', 'react', 'vue', 'angular', 'next.js', 'fastapi', 'rails', 'laravel']
            for fw in fw_keywords:
                pattern = r'\b' + re.escape(fw) + r'\b'
                if re.search(pattern, answer.lower()):
                    answer_frameworks.add(fw)
            if answer_frameworks:
                has_technical_claim = True
            answer_dbs = set()
            db_keywords = ['postgresql', 'postgres', 'mysql', 'redis', 'mongodb', 'sqlite', 'sqlite3', 'mariadb', 'oracle', 'sql server']
            for db in db_keywords:
                pattern = r'\b' + re.escape(db) + r'\b'
                if re.search(pattern, answer.lower()):
                    answer_dbs.add(db)
            if answer_dbs:
                has_technical_claim = True
            if answer_files:
                has_technical_claim = True
        
        # Vague answer: anchor matches but minimal technical indicators
        # Require at least 2 technical indicators OR a technical claim for present/partial
        is_vague = (meaningful_anchor_count > 0 and technical_indicators < 2 and not has_technical_claim)
        
        # Determine label
        # Bug 2 fix: Require at least one repo-derived anchor match for present/partial
        # Repo-derived anchors include: explicit anchors from fact, repo identifiers (ident_matches),
        # numbers from fact (number_matches), files from fact (file_matches)
        # A fact may be present/partial only if answer contains one of these
        has_repo_anchor = meaningful_anchor_count > 0 or len(ident_matches) > 0 or len(number_matches) > 0 or len(file_matches) > 0
        
        # R7-1: Require supporting quotes for present/partial labels
        has_supporting_quotes = len(all_quotes) > 0
        
        if contradicted:
            return "contradicted", all_quotes, contradiction_details
        elif not has_repo_anchor or is_vague or not has_supporting_quotes:
            return "absent", all_quotes, []
        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.5) or (len(ident_matches) >= max(1, len(meaningful_anchors) * 0.5)):
            return "present", all_quotes, []
        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.25) or (len(ident_matches) >= max(1, len(meaningful_anchors) * 0.25)):
            return "partial", all_quotes, []
        else:
            return "absent", all_quotes, []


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


def generate_assessment(judgments: List[Judgment], coverage: float, contradictions: List[str], fact_texts: Dict[str, str] = None) -> str:
    """Generate assessment text from judgments."""
    fact_texts = fact_texts or {}
    
    def get_fact_text(fact_id: str) -> str:
        """Get human-readable fact text, with fallback to descriptive text based on fact_id."""
        if fact_id in fact_texts:
            return fact_texts[fact_id]
        # Fallback: generate descriptive text from fact_id
        # Fact IDs are like "T1_what_purpose", "T2_how_flow", etc.
        parts = fact_id.split('_')
        if len(parts) >= 2:
            template_part = parts[0]  # T1, T2, etc.
            fact_part = '_'.join(parts[1:])  # what_purpose, how_flow, etc.
            # Convert to readable
            fact_part = fact_part.replace('_', ' ')
            return f"{fact_part}"
        return fact_id
    
    covered_facts = [get_fact_text(j.fact_id) for j in judgments if j.label in ("present", "partial")]
    missing_facts = [get_fact_text(j.fact_id) for j in judgments if j.label == "absent"]
    contradicted_facts = [get_fact_text(j.fact_id) for j in judgments if j.label == "contradicted"]
    
    parts = []
    if covered_facts:
        parts.append(f"Covered: {', '.join(covered_facts)}")
    if missing_facts:
        parts.append(f"Missing: {', '.join(missing_facts)}")
    if contradicted_facts:
        parts.append(f"Contradicted: {', '.join(contradicted_facts)}")
    
    parts.append(f"Coverage: {coverage:.0%}")
    return ". ".join(parts)


def determine_follow_up(judgments: List[Judgment], coverage: float, plan_area: Optional[Area] = None, fact_texts: Dict[str, str] = None) -> Optional[str]:
    """Determine follow-up question based on gaps."""
    if coverage >= H6_PASS_COVERAGE:
        return None
    
    fact_texts = fact_texts or {}
    
    def get_fact_text(fact_id: str) -> str:
        """Get human-readable fact text, with fallback to descriptive text based on fact_id."""
        if fact_id in fact_texts:
            return fact_texts[fact_id]
        parts = fact_id.split('_')
        if len(parts) >= 2:
            fact_part = '_'.join(parts[1:])
            fact_part = fact_part.replace('_', ' ')
            return f"{fact_part}"
        return fact_id
    
    # Find uncovered facts with anchors
    gaps = []
    for j in judgments:
        if j.label in ("absent", "partial"):
            gaps.append(get_fact_text(j.fact_id))
    
    if not gaps:
        return None
    
    # Return a human-readable follow-up hint
    gap_text = ", ".join(gaps[:2])
    return f"Follow up on: {gap_text}"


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