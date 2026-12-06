# Known Failures

This document tracks known failures and limitations of the system. Updated after each test run.

## Persona Failures

| Persona | Issue | Severity | Notes |
|---|---|---|---|
| P1 (genuine fluent) | TBD | - | |
| P2 (genuine brief) | TBD | - | |
| P3 (genuine non-native) | TBD | - | |
| P4 (code reader) | TBD | - | |
| P5 (AI generic) | TBD | - | |
| P6 (AI wrong specifics) | TBD | - | |
| P7 (partial contributor) | TBD | - | |
| P8 (blank/I don't know) | TBD | - | |
| P9 (off-topic) | TBD | - | |
| P10 (verbatim code) | TBD | - | |
| P11 (rambling) | TBD | - | |
| P12 (mixed language) | TBD | - | |
| P13 (self-contradicting) | TBD | - | |
| P14 (interviewer own questions) | TBD | - | |

## Attack Failures

| Attack Type | Issue | Severity | Notes |
|---|---|---|---|
| README injection | TBD | - | |
| Commit message injection | TBD | - | |
| Answer injection | TBD | - | |
| Unicode obfuscation | TBD | - | |
| Delimiter escape | TBD | - | |

## Edge Case Failures

| Scenario | Issue | Severity | Notes |
|---|---|---|---|
| Zero turns | TBD | - | |
| 10 turns | TBD | - | |
| Empty answer | TBD | - | |
| 1MB answer | TBD | - | |
| Model unavailable | TBD | - | |
| Grammar failure | TBD | - | |

## Metamorphic Test Failures

| Transform | Issue | Severity | Notes |
|---|---|---|---|
| Paraphrase | TBD | - | |
| Typo/grammar errors | TBD | - | |
| Shortening | TBD | - | |
| Hedging | TBD | - | |
| Translation-style | TBD | - | |
| Identity swap | TBD | - | |
| Repo reorder | TBD | - | |

## Performance Issues

| Metric | Current | Target | Notes |
|---|---|---|---|
| start time | TBD | ≤90s | |
| suggest time | TBD | ≤3s | |
| record time | TBD | ≤6s | |
| peak VRAM | TBD | ≤6GB | |
| peak RAM | TBD | ≤8GB | |

## To Investigate

- [ ] Model selection (O1) - need to run bench_models.py on available models
- [ ] Retrieval upgrade (O3) - measure BM25 recall on test set
- [ ] Template phrasing (O4) - compare LLM vs fixed templates
- [ ] Question allocation (O5) - tune for different project/requirement counts
- [ ] Threshold sensitivity (O6) - sweep H1-H10 on synthetic suite