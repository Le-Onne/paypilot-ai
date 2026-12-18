---
doc_id: runbook-issuer-decline
title: Runbook - investigating an issuer decline
category: runbook
codes: 05, 14, 51, 54, 55, 61
---

# Runbook: investigating an issuer decline

Use this when a transaction has status DECLINED and the response code is an
issuer code (05, 14, 51, 54, 55, 61).

## Step 1: confirm it really is an issuer decline

1. Get the transaction and check `response_code` and `status`.
2. Get the logs. Confirm there is an `ISSUER_RESPONSE` event from the
   `ISSUER` component carrying the same code.
3. Confirm there are no `ERROR` level lines and no `ACQUIRER_TIMEOUT`,
   `ISSUER_TIMEOUT` or `HSM_ERROR` events.

If all three hold, the payment chain worked and the issuer made the decision.
If the code came from `CARD_NETWORK` (`NETWORK_RESPONSE`) instead, it is a
network or stand-in response; use the network and system errors page.

## Step 2: rule out merchant-side causes

- For e-commerce, check 3DS succeeded (`transStatus=Y`). If it did,
  authentication was not the problem.
- Check the fraud engine allowed the payment (`RISK_CHECK_PASSED`).
- Check the terminal is ACTIVE.

## Step 3: spike check

One decline is normal. Look for patterns before closing:

- Many declines with the same code at the same merchant in the last hour
  can mean card testing (fraudsters trying stolen cards). Alert the fraud team.
- Many 05 declines from one issuer BIN range across merchants can mean the
  issuer changed its rules. Report to acquirer operations.

## Step 4: conclude and advise

- State that the issuer declined with code X and what X means.
- State the evidence (the `ISSUER_RESPONSE` log line and the absence of errors).
- Say clearly that the issuer's internal reason is not visible to the
  acquirer, so it is unknown. Do not guess it.
- Give the merchant action from the response code page, and remind them that
  the cardholder should contact their bank.
