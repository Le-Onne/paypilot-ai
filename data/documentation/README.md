# PayPilot knowledge base (synthetic)

These Markdown files are the documents the RAG system searches. They are
written for this project and describe a **fictional** acquirer and gateway
("PayPilot Acquiring"). They are realistic but are not official scheme,
ISO 8583 or bank documentation.

Folders:

- `response_codes/`: what each response code means and what to do about it
- `concepts/`: how a card payment flows, 3-D Secure, timeouts and reversals
- `runbooks/`: step-by-step investigation guides for support engineers
- `policies/`: what support may tell merchants, and when to escalate

Every file starts with a small header (front matter) between `---` lines:

```
---
doc_id: rc-issuer-declines        # unique, stable id (used in chunk ids and citations)
title: Issuer decline codes        # shown in search results
category: response_code            # response_code | concept | runbook | policy
codes: 05, 14, 51                  # response codes this doc talks about (optional)
---
```

After editing any file here, rebuild the index: `python scripts/build_index.py`.
