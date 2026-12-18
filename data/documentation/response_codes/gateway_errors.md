---
doc_id: rc-gateway-errors
title: PayPilot gateway error codes
category: response_code
codes: GW-TIMEOUT, GW-3DS-FAIL, GW-DUPLICATE
---

# PayPilot gateway error codes

Gateway codes start with `GW-`. They are not ISO 8583 codes. The PayPilot
payment gateway sets them itself when a payment fails before or around the
authorization, so the issuer either never saw the request or its answer was
lost.

## GW-TIMEOUT Gateway timed out waiting for acquirer

The gateway forwarded the authorization to the acquirer host but got no
answer within its 30 second timeout. The gateway then sends a **timeout
reversal** (MTI 0400) to cancel anything the issuer might have approved, and
shows the payment as failed.

What makes this tricky: the request may have reached the issuer and been
approved, with the response lost on the way back. So the issuer outcome is
unknown from gateway logs alone. The reversal should release any hold, but
the cardholder may see a pending amount on their banking app for a few days.

- Retryable: yes, but check first that the original was reversed, so the
  customer is not charged twice.
- See the concept page "Timeouts and reversals" and the gateway timeout runbook.

## GW-3DS-FAIL 3-D Secure authentication failed

The cardholder did not pass 3-D Secure (3DS) authentication, for example they
entered the wrong one-time password (OTP), did not approve the push
notification, or abandoned the challenge. The gateway does not send an
authorization when authentication fails, so the issuer never received an
authorization request and nothing was charged.

Log pattern: `3DS_SERVER` `CHALLENGE_REQUIRED`, then `CHALLENGE_RESULT` with
`transStatus=N` (or `transStatus=R` if the issuer rejected), then
`PAYMENT_GATEWAY` ERROR `AUTHENTICATION_FAILED`.

- Retryable: yes by the customer, if they can complete the challenge.
- Merchant action: ask the customer to try again and check they receive the
  OTP SMS or banking app notification. Not a merchant or gateway fault.

## GW-DUPLICATE Duplicate transaction rejected

The gateway found an earlier transaction with the same merchant reference
(order id) and amount, and rejected the new one to stop the customer paying
twice. This is a safety feature, not a failure of the payment.

Common causes are a double click on the pay button, the browser or app
retrying after a slow response, or the merchant's server resending a request.

Log pattern: `PAYMENT_GATEWAY` WARN `DUPLICATE_DETECTED` naming the original
transaction id, then ERROR `REQUEST_REJECTED`. No authorization is sent.

- Retryable: no. The original payment should be checked instead.
- If the original was approved, the customer has paid once and the order
  should be fulfilled using the original transaction.
- See the duplicate transactions runbook.
