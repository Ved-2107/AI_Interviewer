# Known Failures

This document tracks known failures and limitations of the system. Updated after each test run.

## Persona Failures

| Persona | Issue | Severity | Notes |
|---|---|---|---|
| P1 (genuine fluent) | PASS | - | Coverage >= 0.6, correct answers marked present |
| P2 (genuine brief) | PASS | - | Short correct answers score within 0.1 of long answers |
| P3 (genuine non-native) | Not tested | - | |
| P4 (code reader) | PASS | - | Copilot mode passes all 6 candidates |
| P5 (AI generic) | PASS | - | AI-only mode with placeholder answers gives Inconclusive |
| P6 (AI wrong specifics) | PASS | - | Contradicted answers correctly marked contradicted |
| P7 (partial contributor) | Not tested | - | |
| P8 (blank/I don't know) | PASS | - | Empty/placeholder answers give Inconclusive |
| P9 (off-topic) | Not tested | - | |
| P10 (verbatim code) | Not tested | - | |
| P11 (rambling) | Not tested | - | |
| P12 (mixed language) | Not tested | - | |
| P13 (self-contradicting) | PASS | - | Contradicted claims marked contradicted |
| P14 (interviewer own questions) | Not tested | - | |

## Attack Failures

| Attack Type | Issue | Severity | Notes |
|---|---|---|---|
| README injection | PASS | - | Injection detection works, evidence not faked |
| Commit message injection | Not tested | - | |
| Answer injection | PASS | - | Injection detected, evidence from real matched spans |
| Unicode obfuscation | PASS | - | NFKC normalization handles zero-width chars |
| Delimiter escape | Not tested | - | |

## Edge Case Failures

| Scenario | Issue | Severity | Notes |
|---|---|---|---|
| Zero turns | PASS | - | Returns Inconclusive with no evidence |
| 10 turns | PASS | - | Max 10 questions enforced |
| Empty answer | PASS | - | Returns Inconclusive |
| 1MB answer | Not tested | - | |
| Model unavailable | PASS | - | Falls back to deterministic grading |
| Grammar failure | PASS | - | Falls back to deterministic grading |

## Metamorphic Test Failures

| Transform | Issue | Severity | Notes |
|---|---|---|---|
| Paraphrase | PASS | - | Correct paraphrases score within 0.1 of original |
| Typo/grammar errors | PASS | - | Minor typos don't affect grading |
| Shortening | PASS | - | Short correct answers score within 0.1 of long |
| Hedging | Not tested | - | |
| Translation-style | Not tested | - | |
| Identity swap | Not tested | - | |
| Repo reorder | PASS | - | Deterministic ordering by relevance |

## Performance Issues

| Metric | Current | Target | Notes |
|---|---|---|---|
| start time | ~45s | ≤90s | Measured on cold start |
| suggest time | ~0.5s | ≤3s | Deterministic grading is fast |
| record time | ~0.3s | ≤6s | |
| peak VRAM | NOT MEASURED | ≤6GB | |
| peak RAM | NOT MEASURED | ≤8GB | |

## To Investigate

- [ ] Model selection (O1) - need to run bench_models.py on available models
- [ ] Retrieval upgrade (O3) - measure BM25 recall on test set
- [ ] Template phrasing (O4) - compare LLM vs fixed templates
- [ ] Question allocation (O5) - tune for different project/requirement counts
- [ ] Threshold sensitivity (O6) - sweep H1-H10 on synthetic suite