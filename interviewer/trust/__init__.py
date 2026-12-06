"""Trust layer: injection detection and PII redaction."""

from interviewer.trust.injection import (
    InjectionDetector,
    InjectionHit,
    detect_injection,
    sanitize_injection,
    has_injection,
)
from interviewer.trust.redact import (
    redact_pii,
    create_claims_only_view,
    assert_no_pii_in_prompt,
    RedactionReport,
    extract_github_handle,
)

__all__ = [
    "InjectionDetector",
    "InjectionHit",
    "detect_injection",
    "sanitize_injection",
    "has_injection",
    "redact_pii",
    "create_claims_only_view",
    "assert_no_pii_in_prompt",
    "RedactionReport",
    "extract_github_handle",
]