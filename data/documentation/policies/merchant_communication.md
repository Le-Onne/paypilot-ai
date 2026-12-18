---
doc_id: policy-merchant-communication
title: Policy - communicating payment failures to merchants
category: policy
---

# Policy: communicating payment failures to merchants

Support engineers and any AI assistant answering merchants must follow these
rules.

## What we may say

- The response code, its standard meaning and whether it is retryable.
- Which part of the chain made the decision (issuer, card network, acquirer,
  gateway, 3DS).
- Whether the cardholder could have been charged, and whether a reversal was
  sent.
- What the merchant and the cardholder can do next.

## What we must not say

- Never invent the issuer's reason for a decline. For 05 we say "the bank
  declined without giving a reason", not "the card was flagged for fraud".
- Never share full card numbers. Use the last 4 digits only.
- Never share internal hostnames, HSM names, or fraud scores with merchants.
- Never promise that funds will be released by a specific time; give the
  usual range and advise the cardholder to check with their bank.

## Stating uncertainty

When the evidence does not show something, say so plainly, for example "the
logs do not show whether the issuer approved before the timeout". A clear
"unknown" is better than a confident guess.

## Suggested wording

- Issuer decline: "The customer's bank declined this payment (code 05, do
  not honour). Banks do not share the reason with us. Please ask the customer
  to use another card or contact their bank."
- Timeout with reversal: "The payment timed out before we received the bank's
  answer. We automatically cancelled it, so the customer will not be charged.
  Any pending amount will drop off. The customer can pay again."
- Duplicate: "This was a duplicate of an earlier payment for the same order,
  which was approved. The customer paid once. No action needed."
