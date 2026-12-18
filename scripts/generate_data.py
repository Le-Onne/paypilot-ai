"""Generate synthetic transactions and processing logs from scenarios.json.

Every scenario names a `flow` (approved, issuer_decline, gateway_timeout, ...).
Each flow is a small function that writes the log "story" for that kind of
payment, step by step, the way the real systems would log it:

    POS_TERMINAL -> PAYMENT_GATEWAY -> FRAUD_ENGINE -> ACQUIRER_HOST
                 -> CARD_NETWORK -> ISSUER -> ... and back

On top of the hand-written scenarios we add some random "background" traffic
(mostly approvals) so the database looks like a real day of payments. The
random generator uses a fixed seed, so every run produces the same data.

Usage (from the paypilot-ai/ folder):
    python scripts/generate_data.py            # writes JSON files under data/
    python scripts/generate_data.py --extra 50 # more background transactions

The seed script (scripts/seed_db.py) calls build_dataset() directly, so
writing the JSON files is optional: they are there so you can read the data.
"""

from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
REFERENCE_FILE = DATA_DIR / "transactions" / "reference_data.json"
SCENARIOS_FILE = DATA_DIR / "transactions" / "scenarios.json"

CURRENCY = "MYR"

# Which final status each flow produces.
FLOW_STATUS = {
    "approved": "APPROVED",
    "issuer_decline": "DECLINED",
    "issuer_unavailable": "DECLINED",
    "acquirer_malfunction": "DECLINED",
    "gateway_timeout": "FAILED",
    "three_ds_failure": "FAILED",
    "duplicate": "FAILED",
    # Phase 5: harder variants for the evaluation set
    "repeated_decline": "DECLINED",
    "network_link_down": "DECLINED",
    "acquirer_db_timeout": "DECLINED",
    "gateway_timeout_late_approval": "FAILED",
    "gateway_timeout_reversal_failed": "FAILED",
    "three_ds_abandoned": "FAILED",
    "three_ds_rejected": "FAILED",
    "stand_in_approved": "APPROVED",
    "approved_after_challenge": "APPROVED",
}


# ---------------------------------------------------------------------------
# Log builder: collects log lines with increasing timestamps
# ---------------------------------------------------------------------------
@dataclass
class LogBuilder:
    transaction_id: str
    clock: datetime  # time of the most recent log line
    lines: list[dict] = field(default_factory=list)

    def add(self, delay_ms: int, component: str, level: str, event: str, message: str) -> None:
        """Append one log line, `delay_ms` milliseconds after the previous one."""
        self.clock += timedelta(milliseconds=delay_ms)
        self.lines.append(
            {
                "transaction_id": self.transaction_id,
                "sequence": len(self.lines) + 1,
                "logged_at": self.clock.isoformat(timespec="milliseconds"),
                "component": component,
                "level": level,
                "event": event,
                "message": message,
            }
        )


# ---------------------------------------------------------------------------
# Shared steps used by several flows
# ---------------------------------------------------------------------------
def _money(txn: dict) -> str:
    return f"{txn['currency']} {txn['amount']}"


def _start(log: LogBuilder, txn: dict) -> None:
    """Steps from card/checkout up to the fraud check."""
    if txn["entry_mode"] == "ECOM":
        log.add(0, "PAYMENT_GATEWAY", "INFO", "CHECKOUT_RECEIVED",
                f"Checkout request received from {txn['terminal_id']}. "
                f"Merchant reference {txn['merchant_reference']}. Amount {_money(txn)}.")
    else:
        log.add(0, "POS_TERMINAL", "INFO", "CARD_READ",
                f"Card read via {txn['entry_mode']}. Brand {txn['card_brand']}, PAN ****{txn['card_last4']}.")
        log.add(350, "POS_TERMINAL", "INFO", "TXN_INITIATED",
                f"{txn['transaction_type'].title()} initiated on {txn['terminal_id']}: {_money(txn)}.")
        log.add(180, "PAYMENT_GATEWAY", "INFO", "REQUEST_RECEIVED",
                f"Request received from terminal {txn['terminal_id']}. STAN {txn['stan']}.")


def _duplicate_check_ok(log: LogBuilder, txn: dict) -> None:
    if txn["entry_mode"] == "ECOM":
        log.add(15, "PAYMENT_GATEWAY", "INFO", "DUPLICATE_CHECK_PASSED",
                f"No earlier transaction found with merchant reference {txn['merchant_reference']}.")


def _three_ds_ok(log: LogBuilder, txn: dict) -> None:
    if txn["entry_mode"] == "ECOM":
        log.add(220, "3DS_SERVER", "INFO", "AUTHENTICATION_STARTED",
                "3-D Secure 2 authentication started (frictionless flow requested).")
        log.add(1400, "3DS_SERVER", "INFO", "AUTHENTICATION_RESULT",
                "Authentication successful. transStatus=Y, ECI 05.")


def _fraud_ok(log: LogBuilder, rng: random.Random) -> None:
    score = rng.randint(3, 35)
    log.add(60, "FRAUD_ENGINE", "INFO", "RISK_CHECK_PASSED", f"Risk score {score}/100. Decision ALLOW.")


def _to_acquirer(log: LogBuilder, txn: dict) -> None:
    log.add(40, "PAYMENT_GATEWAY", "INFO", "FORWARDED_TO_ACQUIRER",
            "Authorization forwarded to acquirer host.")
    log.add(90, "ACQUIRER_HOST", "INFO", "AUTH_REQUEST_SENT",
            f"Authorization request (MTI 0100) sent to {txn['card_brand']} network. RRN {txn['rrn']}.")


def _to_issuer(log: LogBuilder, txn: dict) -> None:
    log.add(120, "CARD_NETWORK", "INFO", "ROUTED_TO_ISSUER",
            f"Request routed to issuer for card ****{txn['card_last4']}.")


def _back_to_merchant(log: LogBuilder, txn: dict, result_text: str) -> None:
    """Steps from the acquirer back to the terminal / checkout page."""
    log.add(60, "PAYMENT_GATEWAY", "INFO", "RESPONSE_SENT", f"{result_text} returned to {txn['terminal_id']}.")
    if txn["entry_mode"] == "ECOM":
        log.add(150, "PAYMENT_GATEWAY", "INFO", "CHECKOUT_COMPLETED",
                f"Checkout page shown result: {result_text}.")
    else:
        log.add(200, "POS_TERMINAL", "INFO", "TXN_COMPLETED", f"Terminal displayed: {result_text}.")


# ---------------------------------------------------------------------------
# Flows: one function per kind of payment story
# ---------------------------------------------------------------------------
def flow_approved(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    log.add(rng.randint(400, 1200), "ISSUER", "INFO", "ISSUER_RESPONSE",
            f"Issuer response received: 00. Auth code {txn['auth_code']}.")
    log.add(70, "ACQUIRER_HOST", "INFO", "AUTH_RESULT", "Authorization result: APPROVED (response code 00).")
    _back_to_merchant(log, txn, "APPROVED")


def flow_issuer_decline(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    code = txn["response_code"]
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    log.add(rng.randint(400, 1200), "ISSUER", "WARN", "ISSUER_RESPONSE", f"Issuer response received: {code}.")
    log.add(70, "ACQUIRER_HOST", "WARN", "AUTH_RESULT", f"Authorization result: DECLINED (response code {code}).")
    _back_to_merchant(log, txn, "DECLINED")


def flow_issuer_unavailable(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    log.add(10000, "CARD_NETWORK", "ERROR", "ISSUER_TIMEOUT", "No response from issuer within 10s.")
    log.add(20, "CARD_NETWORK", "WARN", "STAND_IN_CHECK",
            "Stand-in processing not enabled for this issuer. Responding on behalf of issuer.")
    log.add(30, "CARD_NETWORK", "WARN", "NETWORK_RESPONSE", "Network response sent to acquirer: 91.")
    log.add(70, "ACQUIRER_HOST", "WARN", "AUTH_RESULT", "Authorization result: DECLINED (response code 91).")
    _back_to_merchant(log, txn, "DECLINED - TRY AGAIN LATER")


def flow_acquirer_malfunction(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    log.add(40, "PAYMENT_GATEWAY", "INFO", "FORWARDED_TO_ACQUIRER", "Authorization forwarded to acquirer host.")
    log.add(2000, "ACQUIRER_HOST", "ERROR", "HSM_ERROR",
            "HSM connection failed while translating PIN block: connection refused (hsm-02:1500).")
    log.add(15, "ACQUIRER_HOST", "ERROR", "AUTH_NOT_SENT",
            "Authorization request not sent to card network due to internal error.")
    log.add(20, "ACQUIRER_HOST", "WARN", "AUTH_RESULT", "Authorization result: DECLINED (response code 96).")
    _back_to_merchant(log, txn, "DECLINED - SYSTEM ERROR")


def flow_gateway_timeout(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    # Nothing comes back: the gateway gives up after its 30-second timeout.
    log.add(30000 - 250, "PAYMENT_GATEWAY", "ERROR", "ACQUIRER_TIMEOUT",
            "No response from acquirer host within 30s timeout.")
    log.add(30, "PAYMENT_GATEWAY", "WARN", "REVERSAL_SENT",
            f"Timeout reversal (MTI 0400) sent for RRN {txn['rrn']}.")
    log.add(800, "ACQUIRER_HOST", "INFO", "REVERSAL_ACK", "Reversal acknowledged by acquirer (MTI 0410).")
    _back_to_merchant(log, txn, "TRANSACTION FAILED - TIMEOUT")


def flow_three_ds_failure(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    log.add(220, "3DS_SERVER", "INFO", "AUTHENTICATION_STARTED",
            "3-D Secure 2 authentication started (frictionless flow requested).")
    log.add(900, "3DS_SERVER", "INFO", "CHALLENGE_REQUIRED", "Issuer ACS requested a challenge (OTP by SMS).")
    log.add(95000, "3DS_SERVER", "WARN", "CHALLENGE_RESULT",
            "Cardholder failed the OTP challenge after 3 attempts. transStatus=N.")
    log.add(40, "PAYMENT_GATEWAY", "ERROR", "AUTHENTICATION_FAILED",
            "3-D Secure authentication failed. Authorization not attempted.")
    _back_to_merchant(log, txn, "PAYMENT FAILED - AUTHENTICATION")


def flow_duplicate(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    original = ctx["transactions_by_id"][txn["duplicate_of"]]
    seconds = int((datetime.fromisoformat(txn["created_at"])
                   - datetime.fromisoformat(original["created_at"])).total_seconds())
    _start(log, txn)
    log.add(15, "PAYMENT_GATEWAY", "WARN", "DUPLICATE_DETECTED",
            f"Merchant reference {txn['merchant_reference']} already used by {original['transaction_id']} "
            f"({original['status']}, same amount, {seconds}s earlier).")
    log.add(5, "PAYMENT_GATEWAY", "ERROR", "REQUEST_REJECTED",
            "Request rejected as duplicate. Authorization not attempted.")
    _back_to_merchant(log, txn, "DUPLICATE - NOT PROCESSED")


# ---------------------------------------------------------------------------
# Phase 5: harder variants, added for the evaluation set. Same codes as above,
# but the log tells a less obvious story.
# ---------------------------------------------------------------------------
def flow_repeated_decline(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """An issuer decline for a card that was already declined minutes ago (customer retrying)."""
    earlier = [ctx["transactions_by_id"][i] for i in txn["earlier_attempts"]]
    ids = ", ".join(e["transaction_id"] for e in earlier)
    code = txn["response_code"]
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    log.add(60, "FRAUD_ENGINE", "INFO", "VELOCITY_CHECK",
            f"Card ****{txn['card_last4']} was declined {len(earlier)} time(s) at this merchant in the last "
            f"10 minutes ({ids}). Below the block threshold of 3.")
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    log.add(rng.randint(400, 1200), "ISSUER", "WARN", "ISSUER_RESPONSE", f"Issuer response received: {code}.")
    log.add(70, "ACQUIRER_HOST", "WARN", "AUTH_RESULT", f"Authorization result: DECLINED (response code {code}).")
    _back_to_merchant(log, txn, "DECLINED")


def flow_network_link_down(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """91 again, but this time the acquirer could not reach the card network at all."""
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    log.add(40, "PAYMENT_GATEWAY", "INFO", "FORWARDED_TO_ACQUIRER", "Authorization forwarded to acquirer host.")
    log.add(90, "ACQUIRER_HOST", "ERROR", "NETWORK_LINK_DOWN",
            f"Connection to {txn['card_brand']} network endpoint failed: link down (no sign-on response).")
    log.add(5000, "ACQUIRER_HOST", "ERROR", "NETWORK_LINK_DOWN",
            "Retry on backup link failed: connection timed out.")
    log.add(20, "ACQUIRER_HOST", "WARN", "AUTH_RESULT",
            "Authorization result: DECLINED (response code 91), generated by acquirer.")
    _back_to_merchant(log, txn, "DECLINED - TRY AGAIN LATER")


def flow_acquirer_db_timeout(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """96 caused by the acquirer's own database, before anything went to the network."""
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    log.add(40, "PAYMENT_GATEWAY", "INFO", "FORWARDED_TO_ACQUIRER", "Authorization forwarded to acquirer host.")
    log.add(3000, "ACQUIRER_HOST", "ERROR", "DB_TIMEOUT",
            f"Merchant configuration lookup for {txn['merchant_id']} timed out after 3000 ms (db-primary).")
    log.add(15, "ACQUIRER_HOST", "ERROR", "AUTH_NOT_SENT",
            "Authorization request not sent to card network due to internal error.")
    log.add(20, "ACQUIRER_HOST", "WARN", "AUTH_RESULT", "Authorization result: DECLINED (response code 96).")
    _back_to_merchant(log, txn, "DECLINED - SYSTEM ERROR")


def flow_gateway_timeout_late_approval(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """The issuer approved, but too late: the gateway had already given up and reversed it."""
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    log.add(30000 - 250, "PAYMENT_GATEWAY", "ERROR", "ACQUIRER_TIMEOUT",
            "No response from acquirer host within 30s timeout.")
    log.add(30, "PAYMENT_GATEWAY", "WARN", "REVERSAL_SENT",
            f"Timeout reversal (MTI 0400) sent for RRN {txn['rrn']}.")
    log.add(2400, "ACQUIRER_HOST", "WARN", "LATE_RESPONSE",
            f"Late issuer response received for RRN {txn['rrn']}: 00 (approved), 32.6s after the request. "
            "Gateway had already timed out.")
    log.add(300, "ACQUIRER_HOST", "INFO", "REVERSAL_ACK",
            "Reversal acknowledged by acquirer (MTI 0410) and forwarded to issuer.")
    _back_to_merchant(log, txn, "TRANSACTION FAILED - TIMEOUT")


def flow_gateway_timeout_reversal_failed(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """A timeout whose reversal was never acknowledged: the cardholder may really have been charged."""
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    log.add(30000 - 250, "PAYMENT_GATEWAY", "ERROR", "ACQUIRER_TIMEOUT",
            "No response from acquirer host within 30s timeout.")
    log.add(30, "PAYMENT_GATEWAY", "WARN", "REVERSAL_SENT",
            f"Timeout reversal (MTI 0400) sent for RRN {txn['rrn']}.")
    log.add(30000, "PAYMENT_GATEWAY", "ERROR", "REVERSAL_TIMEOUT",
            "No acknowledgement for reversal within 30s. Reversal queued for retry.")
    log.add(60000, "PAYMENT_GATEWAY", "ERROR", "REVERSAL_RETRY_FAILED",
            "Reversal retry 3/3 not acknowledged. Manual follow-up required.")
    _back_to_merchant(log, txn, "TRANSACTION FAILED - TIMEOUT")


def flow_three_ds_abandoned(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """The cardholder never finished the 3DS challenge (closed the page or the OTP never came)."""
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    log.add(220, "3DS_SERVER", "INFO", "AUTHENTICATION_STARTED",
            "3-D Secure 2 authentication started (frictionless flow requested).")
    log.add(900, "3DS_SERVER", "INFO", "CHALLENGE_REQUIRED",
            "Issuer ACS requested a challenge (push notification to banking app).")
    log.add(600000, "3DS_SERVER", "WARN", "CHALLENGE_TIMEOUT",
            "Challenge not completed within 10 minutes. No response from cardholder. transStatus=N.")
    log.add(40, "PAYMENT_GATEWAY", "ERROR", "AUTHENTICATION_FAILED",
            "3-D Secure authentication failed. Authorization not attempted.")
    _back_to_merchant(log, txn, "PAYMENT FAILED - AUTHENTICATION")


def flow_three_ds_rejected(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """The issuer rejected authentication outright, without offering a challenge."""
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    log.add(220, "3DS_SERVER", "INFO", "AUTHENTICATION_STARTED",
            "3-D Secure 2 authentication started (frictionless flow requested).")
    log.add(1100, "3DS_SERVER", "WARN", "AUTHENTICATION_RESULT",
            "Issuer ACS rejected authentication without a challenge. transStatus=R, reason code 11 (suspected fraud).")
    log.add(40, "PAYMENT_GATEWAY", "ERROR", "AUTHENTICATION_FAILED",
            "3-D Secure authentication failed. Authorization not attempted.")
    _back_to_merchant(log, txn, "PAYMENT FAILED - AUTHENTICATION")


def flow_stand_in_approved(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """The issuer was down, but the card network approved on its behalf (stand-in). Not a failure."""
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    _three_ds_ok(log, txn)
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    log.add(10000, "CARD_NETWORK", "ERROR", "ISSUER_TIMEOUT", "No response from issuer within 10s.")
    log.add(20, "CARD_NETWORK", "WARN", "STAND_IN_CHECK",
            "Stand-in processing enabled for this issuer. Amount within stand-in limit.")
    log.add(30, "CARD_NETWORK", "INFO", "STAND_IN_APPROVED",
            f"Approved by network stand-in on behalf of issuer: 00. Auth code {txn['auth_code']}.")
    log.add(70, "ACQUIRER_HOST", "INFO", "AUTH_RESULT", "Authorization result: APPROVED (response code 00).")
    _back_to_merchant(log, txn, "APPROVED")


def flow_approved_after_challenge(log: LogBuilder, txn: dict, rng: random.Random, ctx: dict) -> None:
    """Approved online payment where the cardholder had to pass a 3DS challenge first."""
    _start(log, txn)
    _duplicate_check_ok(log, txn)
    log.add(220, "3DS_SERVER", "INFO", "AUTHENTICATION_STARTED",
            "3-D Secure 2 authentication started (frictionless flow requested).")
    log.add(900, "3DS_SERVER", "INFO", "CHALLENGE_REQUIRED", "Issuer ACS requested a challenge (OTP by SMS).")
    log.add(48000, "3DS_SERVER", "INFO", "CHALLENGE_RESULT", "Challenge completed. transStatus=Y, ECI 05.")
    _fraud_ok(log, rng)
    _to_acquirer(log, txn)
    _to_issuer(log, txn)
    log.add(rng.randint(400, 1200), "ISSUER", "INFO", "ISSUER_RESPONSE",
            f"Issuer response received: 00. Auth code {txn['auth_code']}.")
    log.add(70, "ACQUIRER_HOST", "INFO", "AUTH_RESULT", "Authorization result: APPROVED (response code 00).")
    _back_to_merchant(log, txn, "APPROVED")


FLOWS = {
    "approved": flow_approved,
    "issuer_decline": flow_issuer_decline,
    "issuer_unavailable": flow_issuer_unavailable,
    "acquirer_malfunction": flow_acquirer_malfunction,
    "gateway_timeout": flow_gateway_timeout,
    "three_ds_failure": flow_three_ds_failure,
    "duplicate": flow_duplicate,
    "repeated_decline": flow_repeated_decline,
    "network_link_down": flow_network_link_down,
    "acquirer_db_timeout": flow_acquirer_db_timeout,
    "gateway_timeout_late_approval": flow_gateway_timeout_late_approval,
    "gateway_timeout_reversal_failed": flow_gateway_timeout_reversal_failed,
    "three_ds_abandoned": flow_three_ds_abandoned,
    "three_ds_rejected": flow_three_ds_rejected,
    "stand_in_approved": flow_stand_in_approved,
    "approved_after_challenge": flow_approved_after_challenge,
}


# ---------------------------------------------------------------------------
# Building the dataset
# ---------------------------------------------------------------------------
def _load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _make_transaction(spec: dict, index: int, terminals: dict, rng: random.Random) -> dict:
    """Turn a scenario spec into a full transaction row (still a plain dict)."""
    status = FLOW_STATUS[spec["flow"]]
    return {
        "transaction_id": spec["transaction_id"],
        "merchant_id": terminals[spec["terminal_id"]]["merchant_id"],
        "terminal_id": spec["terminal_id"],
        "transaction_type": "PURCHASE",
        "amount": str(Decimal(spec["amount"]).quantize(Decimal("0.01"))),
        "currency": CURRENCY,
        "card_brand": spec["card_brand"],
        "card_last4": spec["card_last4"],
        "entry_mode": spec["entry_mode"],
        "status": status,
        "response_code": spec["response_code"],
        "auth_code": f"{rng.randint(0, 999999):06d}" if status == "APPROVED" else None,
        "stan": f"{index:06d}",
        "rrn": f"6061{index:08d}",
        "merchant_reference": spec.get("merchant_reference"),
        "created_at": spec["created_at"],
    }


def _background_specs(count: int, terminals: dict, rng: random.Random) -> list[dict]:
    """Random everyday traffic: ~85% approved, the rest common declines."""
    specs = []
    start = datetime.fromisoformat("2026-03-01T08:00:00+08:00")
    for i in range(count):
        terminal = rng.choice(list(terminals.values()))
        entry_mode = "ECOM" if terminal["terminal_type"] == "ECOM" else rng.choice(["CHIP", "CONTACTLESS"])
        approved = rng.random() < 0.85
        txn_id = f"TXN-2026-{1001 + i}"
        specs.append({
            "transaction_id": txn_id,
            "flow": "approved" if approved else "issuer_decline",
            "terminal_id": terminal["terminal_id"],
            "amount": f"{rng.uniform(5, 900):.2f}",
            "card_brand": rng.choice(["VISA", "MASTERCARD"]),
            "card_last4": f"{rng.randint(0, 9999):04d}",
            "entry_mode": entry_mode,
            "response_code": "00" if approved else rng.choice(["05", "51", "05", "54"]),
            "merchant_reference": f"BG-ORD-{70000 + i}" if entry_mode == "ECOM" else None,
            "created_at": (start + timedelta(minutes=rng.randint(0, 60 * 24 * 10))).isoformat(),
        })
    return specs


def build_dataset(extra: int = 30, seed: int = 42) -> dict:
    """Build everything the database needs, as plain dicts.

    Returns {"merchants", "terminals", "response_codes", "transactions", "transaction_logs"}.
    Same `extra` and `seed` always give exactly the same output.
    """
    rng = random.Random(seed)
    reference = _load_json(REFERENCE_FILE)
    scenarios = _load_json(SCENARIOS_FILE)["scenarios"]
    terminals = {t["terminal_id"]: t for t in reference["terminals"]}
    known_codes = {c["code"] for c in reference["response_codes"]}

    specs = scenarios + _background_specs(extra, terminals, rng)

    transactions: list[dict] = []
    logs: list[dict] = []
    ctx: dict = {"transactions_by_id": {}}

    for index, spec in enumerate(specs, start=1):
        if spec["flow"] not in FLOWS:
            raise ValueError(f"{spec['transaction_id']}: unknown flow {spec['flow']!r}")
        if spec["response_code"] not in known_codes:
            raise ValueError(f"{spec['transaction_id']}: unknown response code {spec['response_code']!r}")

        txn = _make_transaction(spec, index, terminals, rng)
        # Links to other scenarios, only used to write the logs (not database columns).
        for link in ("duplicate_of", "earlier_attempts"):
            if link in spec:
                txn[link] = spec[link]

        log = LogBuilder(txn["transaction_id"], datetime.fromisoformat(txn["created_at"]))
        FLOWS[spec["flow"]](log, txn, rng, ctx)

        txn.pop("duplicate_of", None)
        txn.pop("earlier_attempts", None)
        ctx["transactions_by_id"][txn["transaction_id"]] = txn
        transactions.append(txn)
        logs.extend(log.lines)

    return {
        "merchants": reference["merchants"],
        "terminals": reference["terminals"],
        "response_codes": reference["response_codes"],
        "transactions": transactions,
        "transaction_logs": logs,
    }


def write_json_files(dataset: dict) -> list[Path]:
    """Save the generated data under data/ so it can be inspected."""
    outputs = {
        DATA_DIR / "transactions" / "transactions.json": dataset["transactions"],
        DATA_DIR / "logs" / "transaction_logs.json": dataset["transaction_logs"],
    }
    for path, rows in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    return list(outputs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--extra", type=int, default=30, help="number of random background transactions")
    parser.add_argument("--seed", type=int, default=42, help="random seed (same seed = same data)")
    args = parser.parse_args()

    dataset = build_dataset(extra=args.extra, seed=args.seed)
    for path in write_json_files(dataset):
        print(f"Wrote {path.relative_to(PROJECT_ROOT)}")
    print(f"{len(dataset['transactions'])} transactions, {len(dataset['transaction_logs'])} log lines.")


if __name__ == "__main__":
    main()
