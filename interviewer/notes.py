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
                self.verified.append(Note(
                    text=f"Turn {turn}: {judgment.fact_id} - {judgment.label}",
                    evidence=[{"type": "answer", "turn": turn, "quote": judgment.answer_quotes[0]}] if judgment.answer_quotes else judgment.code_evidence
                ))
            elif judgment.label == "contradicted":
                self.contradicted.append(Note(
                    text=f"Turn {turn}: {judgment.fact_id} contradicted",
                    evidence=judgment.code_evidence + ([{"type": "answer", "turn": turn, "quote": judgment.answer_quotes[0]}] if judgment.answer_quotes else [])
                ))
        
        # Add unclear for low coverage or vague answers
        if turn_record.coverage_ratio < 0.3:
            self.unclear.append(Note(
                text=f"Turn {turn}: Low coverage ({turn_record.coverage_ratio:.0%}) on {turn_record.area}",
                evidence=[{"type": "answer", "turn": turn, "quote": turn_record.evidence[0].get("quote", "")}] if turn_record.evidence else []
            ))
        
        if turn_record.grounded_tokens == 0:
            self.unclear.append(Note(
                text=f"Turn {turn}: Answer lacks code-grounded specifics",
                evidence=[{"type": "answer", "turn": turn, "quote": turn_record.evidence[0].get("quote", "")}] if turn_record.evidence else []
            ))
        
        # Update project ownership state
        if turn_record.area == "ownership":
            if turn_record.coverage_ratio >= 0.6 and not turn_record.contradictions:
                self.project_ownership_state[project_name] = "author"
            elif turn_record.contradictions:
                self.project_ownership_state[project_name] = "not_author"
            else:
                self.project_ownership_state[project_name] = "unclear"
    
    def update_from_claim_verification(self, project_name: str, claim: str, status: str, evidence: List[Evidence]):
        """Update notes from claim verification in start()."""
        if status == "verified":
            self.verified.append(Note(text=f"{project_name}: {claim}", evidence=evidence))
        elif status == "contradicted":
            self.contradicted.append(Note(text=f"{project_name}: {claim}", evidence=evidence))
        else:
            self.unclear.append(Note(text=f"{project_name}: {claim} (unverifiable)", evidence=evidence))
    
    def update_identity(self, project_name: str, resolved: bool, details: str):
        """Update identity resolution status."""
        if resolved:
            self.verified.append(Note(text=f"{project_name}: Identity resolved - {details}", evidence=[]))
        else:
            self.unclear.append(Note(text=f"{project_name}: Identity unresolved - {details}", evidence=[]))
    
    def update_injection(self, turn: int, hits: List[Any]):
        """Record injection detection."""
        for hit in hits:
            self.unclear.append(Note(
                text=f"Turn {turn}: Injection detected ({hit.pattern_name}) - ignored",
                evidence=[]
            ))
    
    def get_notes(self) -> Notes:
        """Get current notes as dict."""
        return {
            "verified": self.verified,
            "contradicted": self.contradicted,
            "unclear": self.unclear,
        }
    
    def has_contradictions_for_project(self, project_name: str) -> bool:
        """Check if project has unresolved contradictions."""
        return self.project_ownership_state.get(project_name) == "not_author"
    
    def get_project_ownership_state(self, project_name: str) -> str:
        return self.project_ownership_state.get(project_name, "unclear")