---
doc_id: runbook-3ds-failure
title: Runbook - investigating a 3-D Secure failure
category: runbook
codes: GW-3DS-FAIL
---

# Runbook: investigating a 3-D Secure failure

Use this when an e-commerce transaction failed with GW-3DS-FAIL.

## Step 1: read the 3DS log lines

- `AUTHENTICATION_STARTED`: 3DS began.
- `CHALLENGE_REQUIRED`: the issuer asked for a challenge, and which kind
  (OTP by SMS, app approval).
- `CHALLENGE_RESULT`: note the `transStatus` value and any detail such as
  "failed after 3 attempts".
- The time between `CHALLENGE_REQUIRED` and `CHALLENGE_RESULT` tells you how
  long the customer spent. Over 5 minutes usually means they gave up or never
  received the OTP.

## Step 2: classify the failure

- `transStatus=N` after attempts: the cardholder could not authenticate
  (wrong OTP). Customer-side.
- `transStatus=R`: the issuer refused. Customer should call their bank.
- `transStatus=U`: technical failure at the issuer ACS. If several cards from
  the same issuer fail with U, it is an issuer outage; report it.

## Step 3: conclude and advise

- Confirm no authorization was sent (no `AUTH_REQUEST_SENT`), so nothing was
  charged.
- Tell the merchant the customer can retry, and should check their phone can
  receive the bank's SMS or app notification.
- This is not a gateway or merchant fault and does not need escalation unless
  it is an issuer-wide pattern.
