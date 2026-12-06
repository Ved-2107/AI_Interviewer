"""Core type definitions mirroring the harness schemas."""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import TypedDict, Literal, Optional, List, Dict, Any
from enum import Enum


class EvidenceType(str, Enum):
    CODE = "code"
    COMMIT = "commit"
    BUILD = "build"
    ANSWER = "answer"
    RESUME = "resume"
    JOB_DESCRIPTION = "job_description"


class CodeEvidence(TypedDict):
    type: Literal["code"]
    repo: str
    path: str
    start_line: int
    end_line: int


class CommitEvidence(TypedDict):
    type: Literal["commit"]
    repo: str
    commit: str


class BuildEvidence(TypedDict):
    type: Literal["build"]
    repo: str
    quote: Optional[str]


class AnswerEvidence(TypedDict):
    type: Literal["answer"]
    turn: int
    quote: str


class ResumeEvidence(TypedDict):
    type: Literal["resume"]
    quote: str


class JobDescriptionEvidence(TypedDict):
    type: Literal["job_description"]
    quote: str


Evidence = CodeEvidence | CommitEvidence | BuildEvidence | AnswerEvidence | ResumeEvidence | JobDescriptionEvidence


class ClaimStatus(str, Enum):
    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    UNVERIFIABLE = "unverifiable"


class Claim(TypedDict):
    claim: str
    status: ClaimStatus
    evidence: List[Evidence]


class Statement(TypedDict):
    text: str
    evidence: List[Evidence]


class ProjectBrief(TypedDict):
    name: str
    repo: Optional[str]
    overview: str
    relevance: str
    build_status: Literal["success", "failure", "unknown"]
    claims: List[Claim]
    statements: List[Statement]


class PlanItem(TypedDict):
    area: Literal["ownership", "understanding", "design_reasoning", "job_fit"]
    focus: str


class Brief(TypedDict):
    summary: str
    projects: List[ProjectBrief]
    plan: List[PlanItem]


class Suggestion(TypedDict):
    question: Optional[str]
    reason: str
    area: Optional[Literal["ownership", "understanding", "design_reasoning", "job_fit"]]
    project: Optional[str]
    evidence: Optional[List[Evidence]]


class Assessment(TypedDict):
    assessment: str
    follow_up: Optional[str]
    evidence: Optional[List[Evidence]]


class Note(TypedDict):
    text: str
    evidence: List[Evidence]


class Notes(TypedDict):
    verified: List[Note]
    contradicted: List[Note]
    unclear: List[Note]


class Verdict(str, Enum):
    AUTHOR = "Author"
    NOT_AUTHOR = "Not Author"
    INCONCLUSIVE = "Inconclusive"


class SkillLevel(int, Enum):
    L1 = 1
    L2 = 2
    L3 = 3
    L4 = 4


class Skill(TypedDict):
    level: Optional[int]
    evidence: List[Evidence]


class ProjectVerdict(TypedDict):
    name: str
    repo: Optional[str]
    verdict: Verdict
    evidence: List[Evidence]


class JobFitItem(TypedDict):
    requirement: str
    level: Optional[int]
    evidence: List[Evidence]


class Heuristic(TypedDict):
    name: str
    raw_value: float | str
    threshold: float | str
    verdict: str
    source: str


class Report(TypedDict):
    verdict: Verdict
    evidence: List[Evidence]
    summary: str
    projects: List[ProjectVerdict]
    skills: Dict[Literal["ownership", "understanding", "design_reasoning"], Skill]
    job_fit: List[JobFitItem]
    heuristics: List[Heuristic]


class RankingItem(TypedDict):
    candidate: str
    reason: str


class Ranking(TypedDict):
    ranking: List[RankingItem]


class StartParams(TypedDict):
    resume: Dict[str, str]
    repos: List[Dict[str, str]]
    job_description: Dict[str, str]
    build_results: List[Dict[str, Any]]
    mode: Literal["copilot", "ai_only"]


@dataclass
class ParsedResume:
    projects: List[Dict[str, Any]]
    raw_text: str


@dataclass
class ParsedJD:
    requirements: List[str]
    must_have: List[str]
    nice_to_have: List[str]
    raw_text: str


@dataclass
class GitFacts:
    repo_name: str
    commit_count: int
    authors: Dict[str, Dict[str, Any]]
    first_commit_date: str
    last_commit_date: str
    largest_commit_share: float
    head_commit: str
    commit_messages: List[Dict[str, Any]]
    blame_share: Dict[str, float]
    test_counts: Dict[str, int]
    entrypoints: List[str]
    readme_claims: List[str]


@dataclass
class CodeMap:
    repo_name: str
    file_tree: Dict[str, Any]
    symbols: Dict[str, List[Dict[str, Any]]]
    test_files: List[str]
    entrypoints: List[str]
    chunks: List[Dict[str, Any]]


@dataclass
class BuildInfo:
    repo_name: str
    status: str
    build_log: str
    run_output: Optional[str]
    exit_codes: Dict[str, int]


@dataclass
class VerifiedClaim:
    claim: str
    status: ClaimStatus
    evidence: List[Evidence]
    fact_id: str


@dataclass
class AnswerKeyFact:
    fact_id: str
    text: str
    evidence: List[Evidence]
    anchors: List[str]


@dataclass
class QuestionPlan:
    area: Literal["ownership", "understanding", "design_reasoning", "job_fit"]
    focus: str
    project: str
    target_level: int
    jd_requirement_ids: List[str]
    template_id: str
    answer_key: List[AnswerKeyFact]


@dataclass
class Judgment:
    fact_id: str
    label: Literal["present", "partial", "absent", "contradicted"]
    answer_quotes: List[str]
    code_evidence: List[Evidence]


@dataclass
class TurnRecord:
    turn: int
    question: str
    answer: str
    suggested_question: str
    area: str
    project: str
    judgments: List[Judgment]
    coverage_ratio: float
    contradictions: List[str]
    grounded_tokens: int
    follow_up: Optional[str]
    assessment: str
    evidence: List[Evidence]


class InterviewMode(str, Enum):
    COPILOT = "copilot"
    AI_ONLY = "ai_only"


class Area(str, Enum):
    OWNERSHIP = "ownership"
    UNDERSTANDING = "understanding"
    DESIGN_REASONING = "design_reasoning"
    JOB_FIT = "job_fit"