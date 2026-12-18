---
doc_id: concept-timeouts-reversals
title: Timeouts and reversals
category: concept
codes: GW-TIMEOUT, 91
---

# Timeouts and reversals

A timeout happens when one system sends a request and stops waiting before
the answer comes back. Timeouts are dangerous in payments because the request
may still have been processed further down the chain.

## Timeouts at each hop

- Card network to issuer: about 10 seconds. If the issuer is late, the
  network uses stand-in processing or answers 91 itself.
- Gateway to acquirer: 30 seconds in PayPilot. If nothing comes back the
  gateway marks the payment GW-TIMEOUT.
- Terminal to gateway: 60 seconds. The terminal shows "no response" and should
  print a failed receipt.

The time between log lines shows where the wait was. A gap of about 30
seconds before `ACQUIRER_TIMEOUT` means the gateway waited its full timeout.

## Why a timed-out payment might have been charged

The issuer can approve the payment and put a hold on the cardholder's
account, then the approval message is lost or arrives after the gateway gave
up. The merchant sees "failed" but the cardholder sees money held. This is
the most common source of "I was charged but the payment failed" complaints.

## Reversals

To fix this, the system that timed out sends a **reversal** (MTI 0400). A
reversal tells the issuer "cancel the authorization with this RRN if you
approved it". The acquirer acknowledges with MTI 0410 (`REVERSAL_ACK`).

- A reversal releases the hold. Most issuers release it within minutes, but
  some banking apps show the pending amount for up to 7 days.
- A reversal acknowledgment from the acquirer proves the reversal was
  accepted for delivery, not that the issuer has released the funds.
- If no reversal was sent, or it was not acknowledged, the cardholder may have
  a real hold and the case must be escalated to the acquirer operations team.

## Telling the cardholder

If the reversal was acknowledged: any pending amount will disappear without
action, normally within a few days. They should not be charged, and they can
pay again. If they are worried, they can ask their bank to confirm the hold
was released, quoting the date, amount and merchant name.
