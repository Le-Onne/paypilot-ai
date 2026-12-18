---
doc_id: runbook-gateway-timeout
title: Runbook - investigating a gateway timeout
category: runbook
codes: GW-TIMEOUT
---

# Runbook: investigating a gateway timeout

Use this when a transaction failed with GW-TIMEOUT, or a customer says they
were charged but the merchant saw a failed payment.

## Step 1: find how far the request got

Read the logs in order and note the last event before `ACQUIRER_TIMEOUT`:

- If `AUTH_REQUEST_SENT` and `ROUTED_TO_ISSUER` appear, the request reached
  the issuer. The issuer may have approved it.
- If only `FORWARDED_TO_ACQUIRER` appears, the acquirer host may have been
  slow or down before sending to the network.
- Check the gap before `ACQUIRER_TIMEOUT`. About 30 seconds means the gateway
  waited its full timeout.

## Step 2: check the reversal

- Look for `REVERSAL_SENT` (MTI 0400) with the transaction's RRN.
- Look for `REVERSAL_ACK` (MTI 0410) from the acquirer host.
- Both present: any hold should be released automatically. Tell the merchant
  the customer will not be charged and can retry.
- Reversal missing or not acknowledged: escalate to acquirer operations
  (severity 3, or severity 2 if it affects many transactions), quoting the RRN.

## Step 3: check whether it is part of an incident

- Several GW-TIMEOUTs within minutes, across merchants, point to an acquirer
  host or network problem. Check the status page and escalate as severity 2.
- A single timeout is usually a transient network delay.

## Step 4: conclude and advise

- Say the gateway timed out after 30 seconds waiting for the acquirer.
- Say the issuer outcome is unknown from the logs, and whether a reversal
  was sent and acknowledged.
- Advise the merchant not to retry until the reversal is confirmed, to
  avoid charging the customer twice. Then the customer can pay again.
