---
doc_id: runbook-duplicate
title: Runbook - investigating a duplicate transaction rejection
category: runbook
codes: GW-DUPLICATE
---

# Runbook: investigating a duplicate transaction rejection

Use this when a transaction failed with GW-DUPLICATE.

## Step 1: find the original transaction

The `DUPLICATE_DETECTED` log line names the original transaction id, its
status, and how many seconds earlier it happened. Fetch that original
transaction and check:

- Same merchant reference, same amount, same card last 4 digits.
- Its status. If APPROVED, the customer has already paid once.

## Step 2: work out why the request was sent twice

- A few seconds to a minute apart, same browser: most likely a double click
  or the customer pressing back and paying again.
- Exactly regular gaps (for example every 30 seconds): the merchant's server
  is retrying automatically. Their integration should use an idempotency key
  and wait for the first response.
- The original was DECLINED or FAILED and the customer is retrying with the
  same order id: the merchant must create a new merchant reference for each
  new payment attempt, or the gateway will keep rejecting it.

## Step 3: conclude and advise

- The duplicate was blocked by design. No authorization was sent for it, so
  the customer was not charged for the duplicate.
- If the original was approved, the merchant should fulfil the order with the
  original transaction. The customer was charged exactly once.
- If the merchant sees this often, recommend disabling the pay button after
  the first click and using unique merchant references per attempt.
