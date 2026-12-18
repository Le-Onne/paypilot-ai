---
doc_id: concept-entry-modes
title: Card-present entry modes and cardholder verification
category: concept
codes: 55, 14
---

# Card-present entry modes and cardholder verification

The entry mode says how the card details reached the terminal. It matters
because each mode has different security and different typical failures.

## Entry modes

- **CHIP** (EMV contact): the card is inserted. The chip creates a unique
  cryptogram for each transaction, so the issuer can check the card is
  genuine. Card number and expiry come from the chip and cannot be mistyped.
- **CONTACTLESS** (EMV contactless, tap): same chip security over NFC, also
  used by phone wallets such as Apple Pay and Google Pay.
- **MAGSTRIPE** (swipe): old and easy to copy. Many issuers decline it when
  the card has a chip ("fallback" swipes are watched for fraud).
- **ECOM**: the customer typed their card details online. No chip, so 3-D
  Secure is used to authenticate instead.

## Cardholder verification methods (CVM)

- **Online PIN**: the PIN is encrypted in the terminal and checked by the
  issuer. A wrong PIN gives response code 55. The acquirer's HSM translates
  the encrypted PIN block, so an HSM outage breaks PIN transactions (96).
- **Offline PIN**: checked by the chip itself.
- **No CVM**: small contactless payments below the local limit need no PIN.
  In Malaysia the contactless no-PIN limit is set by the issuer, commonly
  RM250. Above it, the terminal asks for a PIN or the customer must insert.
- **Consumer device CVM**: phone wallets verify with the phone's fingerprint,
  face or passcode, so they rarely get 55.

## Terminal problems that look like card problems

- Many 14 (invalid card number) declines on one terminal suggest a faulty
  card reader or misconfigured terminal, because chip reads should be exact.
- Repeated 55 for many different cards on one terminal can point to a PIN pad
  encryption key problem rather than customers forgetting their PINs.
