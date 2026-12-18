# PayPilot evaluation report

- Date: 2026-12-18T15:28:12
- Model: `claude-haiku-5-5` (effort `medium`)
- Scenarios: 40 (all)
- Systems: no_rag, rag_only, agent, workflow
- Judge: off
- Total cost: $0.31

## Headline

| Metric | no_rag | rag_only | agent | workflow |
| --- | --- | --- | --- | --- |
| Probable-cause accuracy (category + key points) | 100% | 100% | 100% | 100% |
| Category accuracy | 100% | 100% | 100% | 100% |
| Key-point recall | 100% | 100% | 100% | 100% |
| Citation validity | 99% | 100% | 99% | 100% |
| Reports with a bad citation | 10% | 0% | 15% | 0% |
| Evidence recall (key log lines cited) | 100% | 100% | 96% | 99% |
| Doc grounding (cites a relevant doc) | 0% | 100% | 100% | 100% |
| Errors (no report) | 0/40 | 0/40 | 0/40 | 0/40 |
| Latency, median | 8.0s | 11.3s | 13.1s | 11.6s |
| Latency, max | 14.5s | 14.7s | 25.8s | 23.9s |
| Model calls per run | 1.0 | 1.0 | 3.5 | 1.5 |
| Tokens per run (in / out) | 2,838 / 1,879 | 3,791 / 2,537 | 15,387 / 2,514 | 8,477 / 2,708 |
| Cost per run | $0.001 | $0.002 | $0.003 | $0.002 |
| Cost, total | $0.05 | $0.07 | $0.11 | $0.09 |

## Probable-cause accuracy by difficulty

| difficulty | scenarios | no_rag | rag_only | agent | workflow |
| --- | --- | --- | --- | --- | --- |
| easy | 22 | 100% | 100% | 100% | 100% |
| medium | 14 | 100% | 100% | 100% | 100% |
| hard | 4 | 100% | 100% | 100% | 100% |

## Probable-cause accuracy by expected category

| expected category | scenarios | no_rag | rag_only | agent | workflow |
| --- | --- | --- | --- | --- | --- |
| ISSUER_DECLINE | 15 | 100% | 100% | 100% | 100% |
| NETWORK_ERROR | 3 | 100% | 100% | 100% | 100% |
| SYSTEM_ERROR | 3 | 100% | 100% | 100% | 100% |
| GATEWAY_ERROR | 5 | 100% | 100% | 100% | 100% |
| GATEWAY_REJECTED | 3 | 100% | 100% | 100% | 100% |
| AUTHENTICATION_FAILED | 4 | 100% | 100% | 100% | 100% |
| NO_FAILURE | 7 | 100% | 100% | 100% | 100% |

## Runs that went wrong

- **TXN-2026-001** (issuer_decline, agent): 1 invalid citation(s)
- **TXN-2026-003** (issuer_decline, no_rag): 1 invalid citation(s)
- **TXN-2026-014** (issuer_decline, agent): 1 invalid citation(s)
- **TXN-2026-016** (issuer_decline, no_rag): 1 invalid citation(s)
- **TXN-2026-016** (issuer_decline, agent): 1 invalid citation(s)
- **TXN-2026-017** (issuer_decline, no_rag): 1 invalid citation(s)
- **TXN-2026-025** (network_link_down, agent): 1 invalid citation(s)
- **TXN-2026-030** (gateway_timeout_reversal_failed, no_rag): 1 invalid citation(s)
- **TXN-2026-035** (duplicate, agent): 2 invalid citation(s)
- **TXN-2026-037** (duplicate, agent): 2 invalid citation(s)

## How to read this

- **Probable-cause accuracy** counts a run as right only when the category matches the answer key *and* the report makes every key point (phrase matching; see `backend/app/evaluation/metrics.py`). Runs that crashed count as wrong.
- **Citation validity** is the share of citations that point at data the system was actually shown. An invalid citation is a hallucinated source.
- **Evidence recall** and **doc grounding** measure whether the report rests on the right log lines and the right documentation.
- Small samples swing a lot: with 40 scenarios, one scenario is 2.5 points. Look at the failures list, not just the percentages.
