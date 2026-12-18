---
doc_id: concept-3ds
title: 3-D Secure (3DS) authentication
category: concept
codes: GW-3DS-FAIL
---

# 3-D Secure (3DS) authentication

3-D Secure is how online card payments check that the real cardholder is
paying. Visa calls it Visa Secure and Mastercard calls it Identity Check.
PayPilot uses 3DS version 2 for every e-commerce payment.

Authentication (is this the cardholder?) happens **before** authorization
(does the issuer approve the payment?). If authentication fails, no
authorization request is sent at all.

## Frictionless and challenge flows

The `3DS_SERVER` sends data about the payment and the device to the issuer's
Access Control Server (ACS). The ACS then decides:

- **Frictionless**: the ACS trusts the payment from the data alone. The
  customer sees nothing. Log: `AUTHENTICATION_RESULT` with `transStatus=Y`.
- **Challenge**: the ACS wants proof. The customer must enter an OTP sent by
  SMS, approve in their banking app, or use biometrics. Log:
  `CHALLENGE_REQUIRED`, then `CHALLENGE_RESULT`.

## transStatus values

- `Y`: authenticated. Authorization goes ahead.
- `N`: not authenticated, for example the wrong OTP was entered too many times.
- `R`: rejected by the issuer, which does not want this payment to proceed.
- `U`: authentication could not be performed (technical problem at the ACS).
- `A`: attempted; the issuer does not support 3DS but liability still shifts.
- `C`: a challenge is required.

The ECI (electronic commerce indicator) value goes into the authorization.
ECI 05 (Visa) or 02 (Mastercard) means fully authenticated.

## Why 3DS fails

- Cardholder typed the wrong OTP, or the OTP expired.
- OTP SMS did not arrive (wrong phone number at the bank, poor signal,
  roaming abroad).
- Cardholder closed the challenge window or it timed out (usually 5 minutes).
- Issuer ACS rejected the payment for risk (`transStatus=R`).
- ACS outage (`transStatus=U`). If many cards from one issuer show U, it is
  an issuer-side outage.

A 3DS failure is not a decline and not a merchant or gateway fault. Nothing
was charged.

## Liability shift

When a payment is fully authenticated with 3DS, liability for fraud
chargebacks moves from the merchant to the issuer. This is why merchants keep
3DS on even though challenges cause some customers to drop out.
