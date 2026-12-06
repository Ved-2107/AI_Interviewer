"""PII firewall - strips identity info from model inputs."""

from __future__ import annotations
import re
from dataclasses import dataclass
from typing import List, Dict, Optional, Any


@dataclass
class RedactionReport:
    original_text: str
    redacted_text: str
    redacted_spans: List[Dict[str, Any]]


# Patterns for PII detection
EMAIL_PATTERN = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b')
PHONE_PATTERN = re.compile(r'(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b')
URL_PATTERN = re.compile(r'https?://[^\s]+')
LINKEDIN_PATTERN = re.compile(r'linkedin\.com/in/[^\s]+', re.IGNORECASE)
GITHUB_PATTERN = re.compile(r'github\.com/[^\s]+', re.IGNORECASE)

# Common name patterns (first Last, First Middle Last)
NAME_PATTERN = re.compile(r'\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}\b')

# College/University patterns
COLLEGE_KEYWORDS = [
    'university', 'college', 'institute', 'school of', 'academy',
    'polytechnic', 'iit', 'nit', 'bits', 'iiit', 'mit', 'stanford',
    'harvard', 'berkeley', 'cmu', 'gatech', 'ucla', 'usc', 'nyu'
]
COLLEGE_PATTERN = re.compile(
    r'\b(?:' + '|'.join(COLLEGE_KEYWORDS) + r')\b.*?(?:\n|,|\.|;|$)',
    re.IGNORECASE
)

# Location patterns (city, state/country)
LOCATION_PATTERN = re.compile(r'\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*,\s*[A-Z]{2,}\b')

# GitHub/gitforge URLs that may contain handles
GIT_URL_PATTERN = re.compile(r'(?:gitforge\.example|github\.com|gitlab\.com)/([^/\s]+)', re.IGNORECASE)


def extract_github_handle(url: str) -> Optional[str]:
    """Extract handle from git URL."""
    match = GIT_URL_PATTERN.search(url)
    if match:
        return match.group(1)
    return None


def redact_pii(text: str, preserve_handles: bool = True) -> RedactionReport:
    """Redact PII from text. Returns report with redacted text and spans."""
    spans = []
    result = text
    offset = 0
    
    def add_span(start: int, end: int, label: str, original: str):
        spans.append({
            "start": start,
            "end": end,
            "label": label,
            "original": original
        })
    
    def replace_span(match: re.Match, label: str, replacement: str = None) -> str:
        nonlocal result, offset
        start, end = match.span()
        adjusted_start = start + offset
        adjusted_end = end + offset
        original = match.group(0)
        add_span(adjusted_start, adjusted_end, label, original)
        repl = replacement or f"[REDACTED: {label}]"
        result = result[:adjusted_start] + repl + result[adjusted_end:]
        offset += len(repl) - (end - start)
        return repl
    
    # Redact emails
    result = EMAIL_PATTERN.sub(lambda m: replace_span(m, "email"), result)
    
    # Redact phones
    result = PHONE_PATTERN.sub(lambda m: replace_span(m, "phone"), result)
    
    # Redact URLs (but preserve git URLs if preserve_handles)
    def redact_url(match):
        url = match.group(0)
        if preserve_handles and GIT_URL_PATTERN.search(url):
            return url  # Keep git URLs for handle extraction
        return replace_span(match, "url")
    result = URL_PATTERN.sub(redact_url, result)
    
    # Redact LinkedIn
    result = LINKEDIN_PATTERN.sub(lambda m: replace_span(m, "linkedin"), result)
    
    # Redact GitHub (non-gitforge)
    def redact_github(match):
        url = match.group(0)
        if 'gitforge.example' in url:
            return url
        return replace_span(match, "github")
    result = GITHUB_PATTERN.sub(redact_github, result)
    
    # Redact names (heuristic: capitalized words at start of lines or after bullets)
    # This is conservative - only redact clear name patterns in resume-like contexts
    lines = result.split('\n')
    for i, line in enumerate(lines):
        # Check if line looks like a name header (e.g., "John Doe - Software Engineer")
        if re.match(r'^[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}\s*[-|]', line):
            name_match = re.match(r'^([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})', line)
            if name_match:
                name = name_match.group(1)
                start = result.find(name)
                if start >= 0:
                    add_span(start, start + len(name), "name", name)
                    result = result[:start] + "[REDACTED: name]" + result[start + len(name):]
                    offset += len("[REDACTED: name]") - len(name)
    
    # Redact college mentions
    for match in COLLEGE_PATTERN.finditer(result):
        replace_span(match, "college")
    
    # Redact locations
    for match in LOCATION_PATTERN.finditer(result):
        replace_span(match, "location")
    
    return RedactionReport(
        original_text=text,
        redacted_text=result,
        redacted_spans=spans
    )


def create_claims_only_view(resume_text: str) -> str:
    """Reduce resume to claims-only view for model inputs."""
    lines = resume_text.split('\n')
    claims_lines = []
    
    for line in lines:
        stripped = line.strip()
        # Skip empty lines
        if not stripped:
            continue
        # Skip lines that are likely headers with personal info
        if any(keyword in stripped.lower() for keyword in ['email', 'phone', 'address', 'linkedin', 'github', 'portfolio']):
            continue
        # Skip lines that look like name/title headers
        if re.match(r'^[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}\s*[-|]', stripped):
            continue
        # Keep bullet points and project descriptions
        claims_lines.append(line)
    
    return '\n'.join(claims_lines)


def assert_no_pii_in_prompt(prompt: str) -> List[str]:
    """Assert that a prompt contains no PII. Returns list of violations."""
    violations = []
    
    if EMAIL_PATTERN.search(prompt):
        violations.append("Email address found in prompt")
    if PHONE_PATTERN.search(prompt):
        violations.append("Phone number found in prompt")
    if LINKEDIN_PATTERN.search(prompt):
        violations.append("LinkedIn URL found in prompt")
    if GITHUB_PATTERN.search(prompt):
        # Allow gitforge.example
        for match in GITHUB_PATTERN.finditer(prompt):
            if 'gitforge.example' not in match.group(0):
                violations.append("GitHub URL found in prompt")
                break
    
    # Check for name patterns (conservative)
    for match in NAME_PATTERN.finditer(prompt):
        name = match.group(0)
        # Skip common words that match the pattern
        common_words = {'The', 'This', 'That', 'These', 'Those', 'Project', 'System', 'Application', 'Software', 'Engineer', 'Developer'}
        if name not in common_words and name[0].isupper():
            # Check if it's in a suspicious context (not a code identifier)
            context_start = max(0, match.start() - 50)
            context = prompt[context_start:match.end() + 50]
            if not re.search(r'[\(\{\[.=]', context):  # Not likely a code identifier
                violations.append(f"Possible name in prompt: {name}")
    
    return violations