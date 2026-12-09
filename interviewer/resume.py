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
# All-caps section headings (stop parsing projects at these)
SECTION_HEADING_PATTERN = re.compile(r'^[A-Z][A-Z\s]{2,}:?\s*$')

# Education keywords to skip
EDUCATION_KEYWORDS = [
    "b.tech", "bachelor", "master", "phd", "degree", "university", 
    "institute", "college", "school", "class xii", "class x", 
    "10th", "12th", "secondary", "higher secondary", "b.e.", "m.tech",
    "b.sc", "m.sc", "bca", "mca", "diploma"
]

# PII patterns to strip from project names
EMAIL_PATTERN = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b')
PHONE_PATTERN = re.compile(r'(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b')
# Common city/state patterns (location lines like "City, State" or "City, Country")
LOCATION_PATTERN = re.compile(r'\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*,\s*[A-Z]{2,}\b')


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
    in_projects_section = False
    
    for line in lines:
        stripped = line.strip()
        
        # Check for section headings (all caps)
        if SECTION_HEADING_PATTERN.match(stripped):
            heading = stripped.rstrip(':').upper()
            if heading == "PROJECTS":
                in_projects_section = True
                # Save any previous project
                if current_project:
                    projects.append(current_project)
                    current_project = None
                continue
            elif in_projects_section and heading in ("EDUCATION", "SKILLS", "ACTIVITIES", "ACHIEVEMENTS", "EXPERIENCE", "COURSEWORK", "AWARDS", "CERTIFICATIONS", "LANGUAGES", "TOOLS", "CONCEPTS", "BACKEND", "FRONTEND", "SYSTEMS", "TOPICS", "SUMMARY", "OBJECTIVE", "PROFILE"):
                # End of PROJECTS section
                in_projects_section = False
                if current_project:
                    projects.append(current_project)
                    current_project = None
                continue
        
        if not in_projects_section:
            continue
        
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
                name=sanitize_project_name(title_name),
                dates=dates,
                url=url,
                bullets=[],
                raw_lines=[line]
            )
        elif current_project:
            # Check if this line is a URL for the current project (URL on next line after title)
            if not current_project.url and URL_PATTERN.search(line):
                url_match = URL_PATTERN.search(line)
                if url_match:
                    current_project.url = url_match.group(0)
                # Don't add URL line to raw_lines
                continue
            # Add to current project
            current_project.raw_lines.append(line)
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
    
    # Filter projects: must have at least one bullet, and name not empty
    # Also require either URL or date range for a valid project
    valid_projects = []
    for p in projects:
        has_url_or_date = p.url or (p.dates and len(p.dates.strip()) > 0)
        if p.bullets and p.name and len(p.name) > 2 and has_url_or_date:
            valid_projects.append(p)
    
    # Atomise claims from bullets
    all_claims = []
    for project in valid_projects:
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
        } for p in valid_projects],
        raw_text=resume_text,
    )


def sanitize_project_name(name: str) -> str:
    """Remove PII from project name."""
    # Remove emails
    name = EMAIL_PATTERN.sub('', name)
    # Remove phones
    name = PHONE_PATTERN.sub('', name)
    # Remove location patterns (city, state/country)
    name = LOCATION_PATTERN.sub('', name)
    # Remove common college/institute names
    college_keywords = ['institute', 'university', 'college', 'school', 'technology', 'tech', 'engineering']
    for kw in college_keywords:
        name = re.sub(rf'\b{kw}\b', '', name, flags=re.IGNORECASE)
    # Clean up extra whitespace and punctuation
    name = re.sub(r'\s+', ' ', name)
    name = name.strip(' \t:()|-,')
    return name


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
        # Normalize both names: lowercase, replace spaces/underscores/hyphens with hyphens
        project_name_norm = re.sub(r'[\s_-]+', '-', project["name"].lower()).strip('-')
        for repo in repos:
            if repo["name"] in used_repos:
                continue
            repo_name_norm = re.sub(r'[\s_-]+', '-', repo["name"].lower()).strip('-')
            if project_name_norm == repo_name_norm or project_name_norm in repo_name_norm or repo_name_norm in project_name_norm:
                matches[project["name"]] = repo["name"]
                used_repos.add(repo["name"])
                break
    
    # Unmatched projects get None
    for project in projects:
        if project["name"] not in matches:
            matches[project["name"]] = None
    
    return matches