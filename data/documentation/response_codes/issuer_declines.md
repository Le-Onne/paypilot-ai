---
doc_id: rc-issuer-declines
title: Issuer decline response codes (ISO 8583)
category: response_code
codes: 05, 14, 51, 54, 55, 61
---

# Issuer decline response codes (ISO 8583)

An issuer decline means the authorization request reached the cardholder's
bank (the issuer) and the issuer answered "no". The gateway, acquirer and
card network all worked. In the logs you will see an `ISSUER_RESPONSE` event
from the `ISSUER` component carrying the code, followed by `AUTH_RESULT`
DECLINED from the `ACQUIRER_HOST`. There is no `ERROR` level line, because
nothing technically failed.

The acquirer only receives the code. The issuer's internal reason (fraud
rules, account status, risk limits) is never shared with the merchant or the
acquirer, so an investigation should not claim to know it.

## 05 Do not honour

Code 05 is a generic decline. The issuer refused the transaction without
saying why. Common hidden reasons are the issuer's fraud rules, a blocked or
restricted account, unusual spending patterns, or a card that is not enabled
for this type of transaction (for example overseas or online use).

- Retryable: no. Retrying the same card immediately usually gets 05 again,
  and repeated retries can look like card testing to the network.
- Merchant action: ask the customer to use another card or payment method.
- Cardholder action: contact their bank (the number on the back of the card).
- Acquirer action: none, unless many different cards get 05 at the same
  merchant in a short time (see the issuer decline runbook, spike check).

## 14 Invalid card number

The issuer says the card number (PAN) does not exist or is not valid for this
issuer. Typical causes are a mistyped card number in e-commerce, a closed or
replaced card, or a damaged magnetic stripe being read incorrectly.

- Retryable: no, not with the same card number.
- Merchant action: ask the customer to check the card number or use another card.
- If many 14s come from one POS terminal on chip or contactless reads, check
  the terminal, because a correct chip read should not produce wrong numbers.

## 51 Insufficient funds

The account does not have enough available balance or credit for the amount.
Holds from earlier authorizations (for example hotel or fuel pre-auths) reduce
the available balance even if the cardholder thinks they have money.

- Retryable: yes, later or with a smaller amount. Card schemes limit how
  often a merchant may retry a 51 decline (see the retry policy).
- Merchant action: ask for another card, or a smaller amount if appropriate.
- 51 is the cardholder's account state, not a fault anywhere in the payment chain.

## 54 Expired card

The card's expiry date has passed, or the expiry date sent does not match the
issuer's record. On chip and contactless the expiry date comes from the card
itself, so 54 means the physical card really is expired. In e-commerce it can
also mean the customer typed the wrong expiry date.

- Retryable: no, not with the same card details.
- Merchant action: ask for a valid card. For saved cards or subscriptions, the
  customer must update their card details.

## 55 Incorrect PIN

The cardholder entered the wrong PIN. This only happens on card-present
transactions where PIN is the cardholder verification method.

- Retryable: yes, the cardholder may try again with the correct PIN.
- After too many wrong attempts (usually 3) the issuer blocks the PIN, and
  later attempts may return 75 (PIN tries exceeded) or 05.
- Merchant action: let the customer retry once or twice, then ask for another card.

## 61 Exceeds withdrawal or amount limit

The amount is above a limit set by the issuer or the cardholder, such as a
daily spending limit, a per-transaction limit, or a limit for a channel like
contactless or online.

- Retryable: not with the same amount on the same day.
- Merchant action: suggest another card, or splitting payment only if the
  merchant's own rules allow it.
- Cardholder action: ask their bank to raise the limit, often possible in the
  banking app.
