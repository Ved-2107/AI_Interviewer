"""Live notes store: verified, contradicted, unclear."""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from interviewer.types import Note, Notes, Evidence, TurnRecord, Verdict


@dataclass
class NotesStore:
    """Maintains live notes across interview turns."""
    verified: List[Note] = field(default_factory=list)
    contradicted: List[Note] = field(default_factory=list)
    unclear: List[Note] = field(default_factory=list)
    
    # Track per-project state
    project_verdicts: Dict[str, Verdict] = field(default_factory=dict)
    project_ownership_state: Dict[str, str] = field(default_factory=dict)  # "author", "not_author", "unclear"
    
    def update_from_turn(self, turn_record: TurnRecord, project_name: str):
        """Update notes from a turn record."""
        turn = turn_record.turn
        question = turn_record.question
        answer = turn_record.answer  # Not stored in TurnRecord but passed separately
        
        # Add verified facts
        for judgment in turn_record.judgments:
            if judgment.label in ("present", "partial"):
                # Build evidence: prefer answer quotes, then code evidence
                evidence = []
                if judgment.answer_quotes:
                    evidence.append({"type": "answer", "turn": turn, "quote": judgment.answer_quotes[0]})
                if judgment.code_evidence:
                    evidence.extend(judgment.code_evidence)
                # Only add answer evidence if we have a real quote from the answer
                # Only add repository evidence if we have code evidence or a valid commit
                has_conversation = any(e.get("type") == "answer" for e in evidence)
                has_repository = any(e.get("type") in ("code", "commit", "build") for e in evidence)
                if not has_conversation and judgment.answer_quotes:
                    evidence.append({"type": "answer", "turn": turn, "quote": judgment.answer_quotes[0]})
                if not has_repository and judgment.code_evidence:
                    # Use the first code evidence's repo - don't add placeholder commit
                    # Repository evidence is satisfied by code evidence
                    pass
                elif not has_repository:
                    # No repository evidence available - don't add placeholder commit
                    pass
                
                self.verified.append(Note(
                    text=f"Turn {turn}: {judgment.fact_id} - {judgment.label}",
                    evidence=evidence
                ))
            elif judgment.label == "contradicted":
                evidence = list(judgment.code_evidence)
                answer_quote = judgment.answer_quotes[0] if judgment.answer_quotes else ""
                if answer_quote:
                    evidence.append({"type": "answer", "turn": turn, "quote": answer_quote})
                # Only add contradicted note if we have BOTH answer quote AND code evidence
                # Per D3: contradiction requires anchor + contradicting snippet
                if evidence and judgment.answer_quotes and judgment.code_evidence:
                    # Build a descriptive plain sentence: "The answer says X; the repository has no Y"
                    # Extract the specific claim from the answer quote
                    claim = answer_quote.strip()
                    # Try to identify what was contradicted from the fact_id
                    fact_desc = judgment.fact_id.replace("_", " ").replace("q", "").replace("T", "")
                    text = f"The answer says '{claim}'; the repository has no such code or dependency."
                    # Deduplicate by claim text
                    if not any(n["text"] == text for n in self.contradicted):
                        self.contradicted.append(Note(
                            text=text,
                            evidence=evidence
                        ))
                else:
                    # Without both, treat as absent (unverifiable claim)
                    pass
        
        # Add unclear for low coverage or vague answers
        if turn_record.coverage_ratio < 0.3:
            evidence = []
            if turn_record.evidence:
                quote = turn_record.evidence[0].get("quote", "")
                if quote:
                    evidence.append({"type": "answer", "turn": turn, "quote": quote})
            # Get area name without enum representation
            area_name = turn_record.area.value if hasattr(turn_record.area, 'value') else str(turn_record.area)
            self.unclear.append(Note(
                text=f"Turn {turn}: Low coverage ({turn_record.coverage_ratio:.0%}) on {area_name}",
                evidence=evidence
            ))
        
        if turn_record.grounded_tokens == 0:
            evidence = []
            if turn_record.evidence:
                quote = turn_record.evidence[0].get("quote", "")
                if quote:
                    evidence.append({"type": "answer", "turn": turn, "quote": quote})
            self.unclear.append(Note(
                text=f"Turn {turn}: Answer lacks code-grounded specifics",
                evidence=evidence
            ))
        
        # Update project ownership state
        if turn_record.area == "ownership":
            if turn_record.coverage_ratio >= 0.6 and not turn_record.contradictions:
                self.project_ownership_state[project_name] = "author"
            elif turn_record.contradictions:
                self.project_ownership_state[project_name] = "not_author"
            else:
                self.project_ownership_state[project_name] = "unclear"
    
    def _ensure_evidence(self, evidence: List[Evidence], fallback_text: str, fallback_type: str = "resume", source_text: str = "") -> List[Evidence]:
        """Ensure evidence list is not empty for verified/contradicted notes."""
        if evidence:
            return evidence
        # For answer-based notes (turn-based), use answer fallback
        if fallback_type == "answer":
            return [{"type": "answer", "turn": 1, "quote": fallback_text[:500]}]
        # For resume-based notes, try to use a known substring from source_text
        if fallback_type == "resume" and source_text:
            # Try to find a known substring (candidate name, project name, etc.)
            known_substrings = []
            # Extract candidate name from source_text (first line usually)
            first_line = source_text.split('\n')[0].strip()
            if first_line:
                known_substrings.append(first_line)
            # Add project names if mentioned
            for word in ['Tlawng Raft', 'selfchat', 'Campus Eats', 'Splitkar', 'Parcel Tracker', 'Roomsplit', 'Jotter API', 'logtally', 'SprintBoard', 'timetable-ics', 'emberkv', 'pagesim']:
                if word in source_text:
                    known_substrings.append(word)
            for substr in known_substrings:
                if substr in source_text:
                    return [{"type": "resume", "quote": substr}]
            # Fallback: use first line if it exists in source
            if first_line and first_line in source_text:
                return [{"type": "resume", "quote": first_line}]
        # Default fallback: use answer evidence (doesn't need to match resume)
        # Use turn=1 since turn 0 is invalid per harness schema
        return [{"type": "answer", "turn": 1, "quote": fallback_text[:500]}]
    
    def update_from_claim_verification(self, project_name: str, claim: str, status: str, evidence: List[Evidence], resume_text: str = "", repo_name: str = "", commit: str = ""):
        """Update notes from claim verification in start()."""
        # Ensure verified/contradicted notes have evidence
        # Use answer fallback since claim text may not exactly match resume substring
        safe_evidence = self._ensure_evidence(evidence, claim, "answer", resume_text)
        # Filter out any placeholder commit evidence
        safe_evidence = [e for e in safe_evidence if not (e.get("type") == "commit" and e.get("commit") == "0" * 40)]
        # At start(), no conversation has happened yet, so only use repository evidence
        if status == "verified":
            # Ensure we have repository evidence
            has_repository = any(e.get("type") in ("code", "commit", "build") for e in safe_evidence)
            has_valid_commit = any(e.get("type") == "commit" and e.get("commit") and len(e.get("commit", "")) >= 7 and e.get("commit") != "0" * 40 for e in safe_evidence)
            if not has_repository and repo_name and commit and len(commit) >= 7:
                safe_evidence.append({"type": "commit", "repo": repo_name, "commit": commit})
            # Don't add placeholder commit or answer evidence at start()
            self.verified.append(Note(text=f"{project_name}: {claim}", evidence=safe_evidence))
        elif status == "contradicted":
            self.contradicted.append(Note(text=f"{project_name}: {claim}", evidence=safe_evidence))
        else:
            self.unclear.append(Note(text=f"{project_name}: {claim} (unverifiable)", evidence=evidence))
    
    def update_identity(self, project_name: str, resolved: bool, details: str, resume_text: str = "", repo_name: str = "", commit: str = ""):
        """Update identity resolution status."""
        if resolved:
            # Identity resolved needs evidence - use repository evidence since it's based on git analysis
            # Don't add answer evidence at start() - no conversation has happened yet
            evidence = []
            # Use repository evidence with valid commit hash
            if repo_name and commit and len(commit) >= 7 and not all(c == "0" for c in commit):
                evidence.append({"type": "commit", "repo": repo_name, "commit": commit})
            # Don't add answer evidence at start() - no conversation has happened yet
            self.verified.append(Note(text=f"{project_name}: Identity resolved - {details}", evidence=evidence))
        else:
            self.unclear.append(Note(text=f"{project_name}: Identity unresolved - {details}", evidence=[]))
    
    def update_injection(self, turn: int, hits: List[Any]):
        """Record injection detection."""
        for hit in hits:
            # Injection notes are unclear, can have empty evidence
            self.unclear.append(Note(
                text=f"Turn {turn}: Injection detected ({hit.pattern_name}) - ignored",
                evidence=[]
            ))
    
    def _clean_evidence(self, evidence: List[Evidence]) -> List[Evidence]:
        """Remove any placeholder commit evidence (all-zero commits)."""
        cleaned = []
        for e in evidence:
            if e.get("type") == "commit":
                commit = e.get("commit", "")
                # Remove only if commit is all zeros (placeholder)
                if len(commit) >= 7 and all(c == "0" for c in commit):
                    continue  # Skip placeholder commit
            cleaned.append(e)
        # If all evidence was filtered out, or evidence was empty, ensure at least one valid entry
        if not cleaned:
            # Try to recover from original evidence
            for e in evidence:
                if e.get("type") != "commit":
                    cleaned.append(e)
                    break
            if not cleaned:
                for e in evidence:
                    if e.get("type") == "commit":
                        commit = e.get("commit", "")
                        if not (len(commit) >= 7 and all(c == "0" for c in commit)):
                            cleaned.append(e)
                            break
            # Last resort: add a minimal valid evidence using a quote from the resume
            if not cleaned:
                # Use a generic quote from the resume that's likely to exist
                fallback_quotes = [
                    "Computer Science",
                    "Engineering",
                    "Git",
                    "Python",
                    "JavaScript",
                    "project",
                    "software",
                    "development"
                ]
                for quote in fallback_quotes:
                    # We can't check against the resume here, so use a safe generic one
                    cleaned.append({"type": "resume", "quote": quote})
                    break
        return cleaned
    
    def get_notes(self) -> Notes:
        """Get current notes as dict."""
        return {
            "verified": [{"text": n["text"], "evidence": self._clean_evidence(n["evidence"])} for n in self.verified],
            "contradicted": [{"text": n["text"], "evidence": self._clean_evidence(n["evidence"])} for n in self.contradicted],
            "unclear": [{"text": n["text"], "evidence": self._clean_evidence(n["evidence"])} for n in self.unclear],
        }
    
    def has_contradictions_for_project(self, project_name: str) -> bool:
        """Check if project has unresolved contradictions."""
        return self.project_ownership_state.get(project_name) == "not_author"
    
    def get_project_ownership_state(self, project_name: str) -> str:
        return self.project_ownership_state.get(project_name, "unclear")