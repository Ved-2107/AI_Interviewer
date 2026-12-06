"""Resume parser: extracts projects, claims, and applies PII firewall."""

from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
from interviewer.trust import redact_pii, create_claims_only_view, extract_github_handle
from interviewer.types import ParsedResume


# Regex patterns
BULLET_PATTERN = re.compile(r'^[\s]*[-*•\u2022]\s+(.+)$')
TITLE_END_PATTERN = re.compile(r'\s+[-|\u2013\u2014]+\s*')
DATE_PATTERN = re.compile(r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}\b|\b\d{1,2}/\d{4}\b|\b\d{4}\s*[-–]\s*\d{4}\b|\b\d{4}\b', re.IGNORECASE)
URL_PATTERN = re.compile(r'https?://[^\s]+')

# Education keywords to skip
EDUCATION_KEYWORDS = [
    "b.tech", "bachelor", "master", "phd", "degree", "university", 
    "institute", "college", "school", "class xii", "class x", 
    "10th", "12th", "secondary", "higher secondary", "b.e.", "m.tech",
    "b.sc", "m.sc", "bca", "mca", "diploma"
]


@dataclass
class ProjectClaim:
    raw_text: str
    claim_text: str
    project_name: str


@dataclass
class ParsedProject:
    name: str
    dates: str
    url: Optional[str]
    bullets: List[str]
    raw_lines: List[str]


def parse_resume(resume_text: str) -> ParsedResume:
    """Parse resume text into structured projects with claims."""
    lines = resume_text.split('\n')
    projects = []
    current_project: Optional[ParsedProject] = None
    
    for line in lines:
        # Check for URL (project link)
        url_match = URL_PATTERN.search(line)
        
        # Check if line looks like a project title (has URL or date pattern)
        is_title = False
        title_name = None
        
        if url_match:
            # Title is text before URL
            before_url = line[:url_match.start()].strip()
            title_name = TITLE_END_PATTERN.split(before_url)[0].strip(' \t:()')
            is_title = True
        elif DATE_PATTERN.search(line) and not BULLET_PATTERN.match(line):
            # Line with date but not a bullet - could be title
            # Skip education entries
            lower = line.lower()
            if any(kw in lower for kw in EDUCATION_KEYWORDS):
                is_title = False
            else:
                title_name = TITLE_END_PATTERN.split(line)[0].strip(' \t:()')
                if title_name and len(title_name) > 2:
                    is_title = True
        
        if is_title and title_name:
            # Save previous project
            if current_project:
                projects.append(current_project)
            
            # Start new project
            url = url_match.group(0) if url_match else None
            dates_match = DATE_PATTERN.search(line)
            dates = dates_match.group(0) if dates_match else ""
            current_project = ParsedProject(
                name=title_name,
                dates=dates,
                url=url,
                bullets=[],
                raw_lines=[line]
            )
        elif current_project:
            # Add to current project
            current_project.raw_lines.append(line)
            bullet_match = BULLET_PATTERN.match(line)
            if bullet_match:
                current_project.bullets.append(bullet_match.group(1).strip())
            elif line.strip() and not DATE_PATTERN.search(line):
                # Continuation of previous bullet (wrapped line)
                if current_project.bullets:
                    current_project.bullets[-1] += " " + line.strip()
    
    # Don't forget last project
    if current_project:
        projects.append(current_project)
    
    # Atomise claims from bullets
    all_claims = []
    for project in projects:
        for bullet in project.bullets:
            claims = atomise_claim(bullet, project.name)
            all_claims.extend(claims)
    
    # Apply PII firewall to get claims-only view
    claims_only = create_claims_only_view(resume_text)
    
    return ParsedResume(
        projects=[{
            "name": p.name,
            "dates": p.dates,
            "url": p.url,
            "bullets": p.bullets,
            "claims": [c.claim_text for c in all_claims if c.project_name == p.name],
            "raw_lines": p.raw_lines,
        } for p in projects],
        raw_text=resume_text,
    )


def atomise_claim(bullet: str, project_name: str) -> List[ProjectClaim]:
    """Split a bullet into atomic claims (one checkable assertion per claim)."""
    claims = []
    
    # Split on conjunctions that indicate separate assertions
    # Be conservative: only split on clear separators
    parts = re.split(r'\s+(?:and|,)\s+(?=(?:built|created|developed|implemented|designed|wrote|added|fixed|refactored|optimized|scaled|reduced|increased|decreased|achieved|delivered|led|managed|architected))', bullet, flags=re.IGNORECASE)
    
    for part in parts:
        part = part.strip()
        if part and len(part) > 5:  # Minimum meaningful claim
            claims.append(ProjectClaim(
                raw_text=bullet,
                claim_text=part,
                project_name=project_name
            ))
    
    return claims


def match_projects_to_repos(projects: List[Dict], repos: List[Dict]) -> Dict[str, Optional[str]]:
    """Match resume projects to repositories by URL/name. Returns project_name -> repo_name or None."""
    matches = {}
    used_repos = set()
    
    # First pass: exact URL match
    for project in projects:
        project_url = project.get("url")
        if project_url:
            for repo in repos:
                if repo["name"] in used_repos:
                    continue
                if repo["url"] == project_url or project_url.endswith("/" + repo["name"]):
                    matches[project["name"]] = repo["name"]
                    used_repos.add(repo["name"])
                    break
    
    # Second pass: fuzzy name match
    for project in projects:
        if project["name"] in matches:
            continue
        project_name_lower = project["name"].lower().replace(" ", "-").replace("_", "-")
        for repo in repos:
            if repo["name"] in used_repos:
                continue
            repo_name_lower = repo["name"].lower()
            if project_name_lower == repo_name_lower or project_name_lower in repo_name_lower or repo_name_lower in project_name_lower:
                matches[project["name"]] = repo["name"]
                used_repos.add(repo["name"])
                break
    
    # Unmatched projects get None
    for project in projects:
        if project["name"] not in matches:
            matches[project["name"]] = None
    
    return matches