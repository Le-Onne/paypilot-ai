---
doc_id: policy-escalation-retry
title: Policy - escalation severities and retry rules
category: policy
codes: 05, 51, 91, 96, GW-TIMEOUT
---

# Policy: escalation severities and retry rules

## Severity levels

- **Severity 1**: platform-wide outage, for example many 96 errors from an
  HSM failure, or all authorizations timing out. Page the on-call acquirer
  operations engineer immediately. Target response 15 minutes.
- **Severity 2**: one major issuer, card network or region failing (cluster
  of 91s or GW-TIMEOUTs), or a merchant unable to take payments. Target
  response 1 hour.
- **Severity 3**: a single transaction needing manual work, such as a missing
  reversal or a cardholder disputing a hold. Target response 1 business day.
- **No escalation**: normal issuer declines, 3DS failures by the cardholder,
  and duplicate rejections. Answer the merchant directly.

When escalating, always include the transaction id, RRN, STAN, timestamp,
merchant id, terminal id and the relevant log lines.

## Retry rules

Card schemes penalise merchants who retry declined cards too often.

- Do not retry hard declines (05, 14, 54, 61) with the same card. Ask for
  another payment method.
- Soft declines (51, 55, 91, 96, GW-TIMEOUT) may be retried. For 51 the
  merchant may retry at most 4 times in 16 days for recurring payments. For
  91 and 96, wait at least a few minutes.
- For GW-TIMEOUT, retry only after confirming the reversal, to avoid double
  charging.
- Never retry automatically after GW-3DS-FAIL; the cardholder must complete
  authentication themselves.
