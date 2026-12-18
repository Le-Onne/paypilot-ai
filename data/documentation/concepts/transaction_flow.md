---
doc_id: concept-transaction-flow
title: How a card payment flows through PayPilot
category: concept
---

# How a card payment flows through PayPilot

A card payment is a chain of systems. Each one writes log lines with a
`component` name, so knowing the chain tells you where a payment stopped.

## The components in order

1. `POS_TERMINAL` (card-present) reads the card by chip, contactless or
   magnetic stripe and starts the transaction. For e-commerce the payment
   starts at the hosted checkout page instead (`CHECKOUT_RECEIVED`).
2. `PAYMENT_GATEWAY` receives the request, checks for duplicates, runs 3-D
   Secure for online payments and forwards the request to the acquirer.
3. `3DS_SERVER` (e-commerce only) authenticates the cardholder with the issuer.
4. `FRAUD_ENGINE` scores the transaction and decides ALLOW or BLOCK.
5. `ACQUIRER_HOST` is the merchant's bank system. It builds the ISO 8583
   authorization request (MTI 0100) and sends it to the card network.
6. `CARD_NETWORK` (Visa, Mastercard) routes the request to the right issuer
   using the card's BIN (the first 6 to 8 digits).
7. `ISSUER` is the cardholder's bank. It approves (code 00 with an auth code)
   or declines (any other code).

The answer travels back the same way: issuer, network, acquirer, gateway,
then the terminal or checkout page shows the result.

## Reading the logs to find where it stopped

- Last event is `ISSUER_RESPONSE` with a non-00 code: the issuer declined.
  The chain worked. See issuer decline codes.
- `ISSUER_TIMEOUT` and `NETWORK_RESPONSE` from `CARD_NETWORK`: the issuer did
  not answer, the network replied for it (usually 91).
- `HSM_ERROR` or `AUTH_NOT_SENT` from `ACQUIRER_HOST`: an internal acquirer
  fault (usually 96). The request never reached the network.
- `ACQUIRER_TIMEOUT` from `PAYMENT_GATEWAY`: the gateway gave up waiting
  (GW-TIMEOUT). The issuer outcome is unknown.
- `AUTHENTICATION_FAILED` from `PAYMENT_GATEWAY` after a 3DS challenge:
  the cardholder failed 3DS (GW-3DS-FAIL). No authorization was sent.
- `DUPLICATE_DETECTED` then `REQUEST_REJECTED`: duplicate protection
  (GW-DUPLICATE). No authorization was sent.

## Identifiers you will see

- **STAN** (system trace audit number): a 6 digit number the terminal or
  gateway assigns to each message. Used to match a request to its response.
- **RRN** (retrieval reference number): a 12 character reference shared by
  the acquirer, network and issuer. Use it when asking the scheme or issuer
  about a specific transaction.
- **Auth code**: a 6 character code from the issuer, only on approvals. It is
  proof the issuer approved.
- **Merchant reference**: the merchant's own order id, used for e-commerce
  duplicate checks.
- **MTI** (message type indicator): 0100 authorization request, 0110 its
  response, 0400 reversal request, 0410 reversal response.
