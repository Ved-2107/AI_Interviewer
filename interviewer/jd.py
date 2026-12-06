"""Job description parser: extracts requirements with IDs."""

from __future__ import annotations
import re
from dataclasses import dataclass
from typing import List, Dict, Optional
from interviewer.types import ParsedJD


@dataclass
class Requirement:
    id: str
    text: str
    is_must_have: bool
    category: Optional[str] = None


HEADING_PATTERN = re.compile(r'^(#+)\s+(.+)$')
BULLET_PATTERN = re.compile(r'^[\s]*[-*•\u2022]\s+(.+)$')
MUST_HAVE_KEYWORDS = ['must', 'required', 'essential', 'mandatory', 'need', 'have to']
NICE_TO_HAVE_KEYWORDS = ['nice', 'preferred', 'bonus', 'plus', 'advantage', 'desirable', 'good to have']


def parse_job_description(jd_text: str) -> ParsedJD:
    """Parse job description into structured requirements with IDs."""
    lines = jd_text.split('\n')
    requirements = []
    must_have = []
    nice_to_have = []
    
    current_section = ""
    section_level = 0
    in_requirements_section = False
    req_counter = 0
    
    for line in lines:
        heading_match = HEADING_PATTERN.match(line.strip())
        if heading_match:
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            current_section = title.lower()
            section_level = level
            # Check if this is a requirements section
            in_requirements_section = any(kw in current_section for kw in ['requirement', 'qualification', 'skill', 'experience', 'what you', 'what we'])
            continue
        
        # End of requirements section (same or higher level heading)
        if in_requirements_section and heading_match and len(heading_match.group(1)) <= section_level:
            in_requirements_section = False
            continue
        
        bullet_match = BULLET_PATTERN.match(line)
        if bullet_match:
            req_text = bullet_match.group(1).strip()
            if not req_text:
                continue
            
            req_counter += 1
            req_id = f"R{req_counter:03d}"
            
            # Determine if must-have or nice-to-have
            is_must = True  # Default to must-have
            lower_text = req_text.lower()
            
            if any(kw in lower_text for kw in NICE_TO_HAVE_KEYWORDS):
                is_must = False
            elif any(kw in lower_text for kw in MUST_HAVE_KEYWORDS):
                is_must = True
            elif not in_requirements_section:
                # Outside explicit requirements section, check context
                if any(kw in current_section for kw in ['nice', 'preferred', 'bonus', 'plus']):
                    is_must = False
            
            req = Requirement(
                id=req_id,
                text=req_text,
                is_must_have=is_must,
                category=current_section if current_section else None
            )
            
            requirements.append(req)
            if is_must:
                must_have.append(req_text)
            else:
                nice_to_have.append(req_text)
    
    # If no requirements found in sections, treat all bullets as requirements
    if not requirements:
        req_counter = 0
        for line in lines:
            bullet_match = BULLET_PATTERN.match(line)
            if bullet_match:
                req_text = bullet_match.group(1).strip()
                if req_text:
                    req_counter += 1
                    req_id = f"R{req_counter:03d}"
                    req = Requirement(id=req_id, text=req_text, is_must_have=True)
                    requirements.append(req)
                    must_have.append(req_text)
    
    return ParsedJD(
        requirements=[r.text for r in requirements],
        must_have=must_have,
        nice_to_have=nice_to_have,
        raw_text=jd_text,
    )


def get_requirement_objects(jd_text: str) -> List[Requirement]:
    """Get full requirement objects with IDs."""
    lines = jd_text.split('\n')
    requirements = []
    
    current_section = ""
    section_level = 0
    in_requirements_section = False
    req_counter = 0
    
    for line in lines:
        heading_match = HEADING_PATTERN.match(line.strip())
        if heading_match:
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            current_section = title.lower()
            section_level = level
            in_requirements_section = any(kw in current_section for kw in ['requirement', 'qualification', 'skill', 'experience', 'what you', 'what we'])
            continue
        
        if in_requirements_section and heading_match and len(heading_match.group(1)) <= section_level:
            in_requirements_section = False
            continue
        
        bullet_match = BULLET_PATTERN.match(line)
        if bullet_match:
            req_text = bullet_match.group(1).strip()
            if not req_text:
                continue
            
            req_counter += 1
            req_id = f"R{req_counter:03d}"
            
            is_must = True
            lower_text = req_text.lower()
            
            if any(kw in lower_text for kw in NICE_TO_HAVE_KEYWORDS):
                is_must = False
            elif any(kw in lower_text for kw in MUST_HAVE_KEYWORDS):
                is_must = True
            elif not in_requirements_section:
                if any(kw in current_section for kw in ['nice', 'preferred', 'bonus', 'plus']):
                    is_must = False
            
            requirements.append(Requirement(
                id=req_id,
                text=req_text,
                is_must_have=is_must,
                category=current_section if current_section else None
            ))
    
    if not requirements:
        req_counter = 0
        for line in lines:
            bullet_match = BULLET_PATTERN.match(line)
            if bullet_match:
                req_text = bullet_match.group(1).strip()
                if req_text:
                    req_counter += 1
                    requirements.append(Requirement(
                        id=f"R{req_counter:03d}",
                        text=req_text,
                        is_must_have=True
                    ))
    
    return requirements