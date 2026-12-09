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
        else:
            # Pure deterministic grading
            label, _ = grade_fact_deterministic(fact, clean_answer, retrieval_index)
        
        # Debug: log the label
        with open(r"D:\tmp\llm_debug.txt", "a") as f:
            f.write(f"  Fact {fact_id}: label={label}\n")
        
        # Collect evidence
        evidence = []
        answer_quotes = []
        
        if label in ("present", "partial"):
            # Find supporting quotes in ORIGINAL answer (not sanitized) for exact substring matching
            quotes = find_supporting_quotes(answer, fact.anchors)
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
    
    # Build fact_id -> fact_text mapping for human-readable output
    fact_texts = {fact.fact_id: fact.text for fact in answer_key}
    
    # 7. Generate assessment text
    assessment = generate_assessment(judgments, coverage_ratio, contradictions, fact_texts)
    
    # 8. Determine follow-up
    follow_up = determine_follow_up(judgments, coverage_ratio, plan_area=None, fact_texts=fact_texts)
    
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
    """Find code that contradicts the fact (D3: needs anchor + contradicting snippet).
    
    Deterministic contradiction check: look for identifiers/numbers/files in the fact's
    anchors that the answer asserts but don't exist in the code, or differ from the code.
    """
    if not retrieval_index:
        return []
    
    evidence = []
    anchors = [a.lower() for a in fact.anchors]
    
    # Check each anchor for contradictions
    for anchor in anchors:
        # Check if anchor is an identifier that should exist in code
        if retrieval_index.identifiers.lookup(anchor):
            # Identifier exists - not a contradiction
            continue
        
        # Check if anchor looks like a file name
        if '.' in anchor and '/' in anchor:
            # Could be a file path - check if it exists
            pass  # Would need file tree lookup
        
        # Check if anchor is a number that differs from code
        # This would need more context about what the number refers to
    
    # For now, return empty - this is a complex check that requires
    # semantic understanding of what the fact claims vs what code shows
    # The guard_label function handles the main contradiction guard
    return []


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
    
    # Extract identifiers from answer that exist in repo
    repo_idents = set()
    if retrieval_index:
        answer_idents = re.findall(r'\b[a-zA-Z_][a-zA-Z0-9_]{2,}\b', answer)
        for ident in answer_idents:
            if retrieval_index.identifiers.lookup(ident):
                repo_idents.add(ident.lower())
    
    # Extract numbers from answer
    answer_numbers = set(re.findall(r'\b\d+\b', answer))
    
    # Extract file names from answer (words with dots or slashes)
    answer_files = set(re.findall(r'\b[\w/-]+\.\w+\b', answer))
    
    # Check anchor matches (direct anchor word presence)
    anchor_matches = []
    for anchor in anchors:
        if anchor in answer_lower:
            anchor_matches.append(anchor)
    
    # Check identifier matches (repo-grounded) - only count those NOT already covered by anchor matches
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
        
        # Check for language contradictions
        answer_langs = set()
        lang_keywords = ['javascript', 'typescript', 'python', 'java', 'go', 'rust', 'c++', 'c#', 'c sharp', 'ruby', 'php', 'swift', 'kotlin']
        for lang in lang_keywords:
            if lang in answer.lower():
                answer_langs.add(lang)
        if answer_langs and repo_languages and not answer_langs & repo_languages:
            for lang in answer_langs - repo_languages:
                contradicted = True
                contradiction_details.append(f"Language '{lang}' claimed but repo uses {', '.join(repo_languages) or 'other languages'}")
        
        # Check for framework contradictions
        answer_frameworks = set()
        fw_keywords = ['spring', 'django', 'flask', 'express', 'react', 'vue', 'angular', 'next.js', 'fastapi', 'rails', 'laravel']
        for fw in fw_keywords:
            if fw in answer.lower():
                answer_frameworks.add(fw)
        if answer_frameworks and repo_frameworks and not answer_frameworks & repo_frameworks:
            for fw in answer_frameworks - repo_frameworks:
                contradicted = True
                contradiction_details.append(f"Framework '{fw}' claimed but repo uses {', '.join(repo_frameworks) or 'other frameworks'}")
        
        # Check for database contradictions
        answer_dbs = set()
        db_keywords = ['postgresql', 'postgres', 'mysql', 'redis', 'mongodb', 'sqlite', 'sqlite3', 'mariadb', 'oracle', 'sql server']
        for db in db_keywords:
            if db in answer.lower():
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
        
        # POSITIVE EVIDENCE SCORING
        # Only count anchor matches that are meaningful (not just stopwords)
        meaningful_anchors = [a for a in anchors if a.lower() not in {'a', 'an', 'the', 'is', 'is', 'it', 'this', 'that', 'and', 'or', 'but', 'for', 'with', 'has', 'have', 'had', 'do', 'does', 'did', 'doing', 'done', 'be', 'been', 'being', 'was', 'were', 'are', 'is', 'am'}]
        meaningful_anchor_matches = [a for a in anchors if a in answer_lower and a.lower() not in {'a', 'an', 'the', 'is', 'it', 'this', 'that', 'and', 'or', 'but', 'for', 'with', 'has', 'have', 'had', 'do', 'does', 'did', 'doing', 'done', 'be', 'been', 'being', 'was', 'were', 'are', 'is', 'am'}]
        
        # Count meaningful anchor matches (not stopwords)
        meaningful_anchor_count = len([a for a in anchors if a in answer_lower and a.lower() not in {'a', 'an', 'the', 'is', 'it', 'this', 'that', 'and', 'or', 'but', 'for', 'with', 'has', 'have', 'had', 'do', 'does', 'did', 'doing', 'done', 'be', 'been', 'being', 'was', 'were', 'are', 'is', 'am'}])
        
        # Check identifier matches (repo-grounded) - only count those NOT already covered by anchor matches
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
        
        # Check for language contradictions
        answer_langs = set()
        lang_keywords = ['javascript', 'typescript', 'python', 'java', 'go', 'rust', 'c++', 'c#', 'c sharp', 'ruby', 'php', 'swift', 'kotlin']
        for lang in lang_keywords:
            if lang in answer.lower():
                answer_langs.add(lang)
        if answer_langs and repo_languages and not answer_langs & repo_languages:
            for lang in answer_langs - repo_languages:
                contradicted = True
                contradiction_details.append(f"Language '{lang}' claimed but repo uses {', '.join(repo_languages) or 'other languages'}")
        
        # Check for framework contradictions
        answer_frameworks = set()
        fw_keywords = ['spring', 'django', 'flask', 'express', 'react', 'vue', 'angular', 'next.js', 'fastapi', 'rails', 'laravel']
        for fw in fw_keywords:
            if fw in answer.lower():
                answer_frameworks.add(fw)
        if answer_frameworks and repo_frameworks and not answer_frameworks & repo_frameworks:
            for fw in answer_frameworks - repo_frameworks:
                contradicted = True
                contradiction_details.append(f"Framework '{fw}' claimed but repo uses {', '.join(repo_frameworks) or 'other frameworks'}")
        
        # Check for database contradictions
        answer_dbs = set()
        db_keywords = ['postgresql', 'postgres', 'mysql', 'redis', 'mongodb', 'sqlite', 'sqlite3', 'mariadb', 'oracle', 'sql server']
        for db in db_keywords:
            if db in answer.lower():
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
        stopwords = {'a', 'an', 'the', 'is', 'it', 'this', 'that', 'and', 'or', 'but', 'for', 'with', 'has', 'have', 'had', 'do', 'does', 'did', 'done', 'be', 'been', 'being', 'was', 'were', 'are', 'is', 'am', 'my', 'your', 'our', 'their', 'his', 'her', 'its', 'the', 'a', 'an', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as', 'was', 'were', 'been', 'being', 'have', 'has', 'had', 'do', 'does', 'did', 'done', 'be', 'been', 'being', 'was', 'were', 'are', 'is', 'am', 'i', 'you', 'he', 'she', 'we', 'they', 'me', 'him', 'her', 'us', 'them', 'my', 'your', 'our', 'their', 'his', 'her', 'its', 'the', 'a', 'an', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as'}
        
        # Count meaningful anchor matches (exclude stopwords)
        meaningful_anchors = [a for a in anchors if a.lower() not in {'a', 'an', 'the', 'is', 'it', 'this', 'that', 'and', 'or', 'but', 'for', 'with', 'has', 'have', 'had', 'do', 'does', 'did', 'done', 'be', 'been', 'being', 'was', 'were', 'are', 'is', 'am', 'i', 'you', 'he', 'she', 'we', 'they', 'me', 'him', 'her', 'us', 'them', 'my', 'your', 'our', 'their', 'his', 'her', 'its', 'the', 'a', 'an', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as'}]
        meaningful_anchor_count = sum(1 for a in anchors if a in answer_lower and a.lower() not in {'a', 'an', 'the', 'is', 'it', 'this', 'that', 'and', 'or', 'but', 'for', 'with', 'has', 'have', 'had', 'do', 'does', 'did', 'done', 'be', 'been', 'being', 'was', 'were', 'are', 'is', 'am', 'i', 'you', 'he', 'she', 'we', 'they', 'me', 'him', 'her', 'us', 'them', 'my', 'your', 'our', 'their', 'his', 'her', 'its', 'the', 'a', 'an', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'from', 'as'})
        
        # Score the match (positive evidence)
        total_anchor_weight = max(1, len(anchors))  # Use total anchors, not just meaningful ones
        matched_weight = meaningful_anchor_count + len(ident_matches) + len(number_matches) * 2 + len(file_matches) * 2
        
        # Find supporting quotes
        quotes = find_supporting_quotes(answer, fact.anchors)
        
        # Determine label
        if contradicted:
            return "contradicted", quotes
        elif meaningful_anchor_count == 0 and len(ident_matches) == 0 and len(number_matches) == 0 and len(file_matches) == 0:
            return "absent", quotes
        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.5) or (matched_weight >= len(meaningful_anchors) * 0.5 and meaningful_anchor_count > 0):
            return "present", quotes
        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.25) or (matched_weight >= len(meaningful_anchors) * 0.25 and meaningful_anchor_count > 0):
            return "partial", quotes
        else:
            return "absent", quotes
        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.6) or (matched_weight >= len(meaningful_anchors) * 0.6 and meaningful_anchor_count > 0):
            return "present", quotes
        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.3) or (matched_weight >= len(meaningful_anchors) * 0.3 and meaningful_anchor_count > 0):
            return "partial", quotes
        else:
            return "absent", quotes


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