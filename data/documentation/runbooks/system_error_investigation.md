---
doc_id: runbook-system-error
title: Runbook - investigating 91 and 96 system and network errors
category: runbook
codes: 91, 96
---

# Runbook: investigating 91 and 96 system and network errors

## For 91 (issuer or switch inoperative)

1. Confirm the logs show `ROUTED_TO_ISSUER` followed by `ISSUER_TIMEOUT` and a
   `NETWORK_RESPONSE` of 91. There should be no `ISSUER_RESPONSE`.
2. Check `STAND_IN_CHECK`: if stand-in was not enabled, the network had no
   choice but to answer 91.
3. Check other transactions for the same issuer in the same time window. A
   cluster means an issuer outage. Report it to the card scheme through
   acquirer operations (severity 3, or severity 2 if it is a major issuer).
4. Advise: temporary, retry in a few minutes or use a card from another bank.
   The cardholder was not charged.

## For 96 (system malfunction)

1. Look for `ACQUIRER_HOST` ERROR lines such as `HSM_ERROR` and `AUTH_NOT_SENT`.
2. Confirm there is no `AUTH_REQUEST_SENT`: the request never left the
   acquirer, so the issuer never saw it and nobody was charged.
3. Note the failing component from the message (for example `hsm-02`).
4. This is an internal platform fault. Check whether other transactions
   failed with 96 at the same time. If yes, open a severity 1 incident
   (all PIN and chip payments may be affected). If it is a single event,
   severity 3.
5. Advise the merchant to retry after the incident is resolved.
