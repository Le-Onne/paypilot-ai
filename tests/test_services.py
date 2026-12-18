"""Tests for the data generator and the service layer."""

from datetime import datetime
from decimal import Decimal

import pytest

from app.services.log_service import get_transaction_logs
from app.services.transaction_service import TransactionNotFoundError, get_transaction
from scripts.generate_data import FLOW_STATUS, build_dataset

# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------


def test_generator_is_deterministic():
    assert build_dataset(extra=5, seed=7) == build_dataset(extra=5, seed=7)


def test_generator_creates_scenarios_plus_background(dataset):
    ids = [t["transaction_id"] for t in dataset["transactions"]]
    assert len(ids) == len(set(ids)), "transaction ids must be unique"
    scenario_ids = [i for i in ids if not i.startswith("TXN-2026-1")]
    assert len(scenario_ids) == 40  # 14 original scenarios + 26 added for the Phase 5 evaluation
    assert len(ids) > 40, "background transactions should be added too"


def test_every_transaction_has_logs_in_time_order(dataset):
    by_txn: dict[str, list[dict]] = {}
    for line in dataset["transaction_logs"]:
        by_txn.setdefault(line["transaction_id"], []).append(line)

    for txn in dataset["transactions"]:
        lines = by_txn[txn["transaction_id"]]
        assert [line["sequence"] for line in lines] == list(range(1, len(lines) + 1))
        times = [datetime.fromisoformat(line["logged_at"]) for line in lines]
        assert times == sorted(times)


def test_status_matches_response_code(dataset):
    assert set(FLOW_STATUS.values()) == {"APPROVED", "DECLINED", "FAILED"}
    for txn in dataset["transactions"]:
        if txn["status"] == "APPROVED":
            assert txn["response_code"] == "00"
            assert txn["auth_code"] is not None
        else:
            assert txn["response_code"] != "00"
            assert txn["auth_code"] is None


# ---------------------------------------------------------------------------
# transaction_service
# ---------------------------------------------------------------------------


def test_get_transaction_txn_2026_001(db):
    """The headline scenario from the project blueprint."""
    txn = get_transaction(db, "TXN-2026-001")

    assert txn.amount == Decimal("250.00")
    assert txn.currency == "MYR"
    assert txn.card_brand == "VISA"
    assert txn.status == "DECLINED"
    assert txn.response_code == "05"
    assert txn.response.description == "Do not honour"
    assert txn.response.category == "ISSUER_DECLINE"
    assert txn.merchant.name == "Kedai Kopi Lestari"
    assert txn.terminal.terminal_type == "POS"


def test_get_transaction_unknown_id_raises(db):
    with pytest.raises(TransactionNotFoundError):
        get_transaction(db, "TXN-DOES-NOT-EXIST")


# ---------------------------------------------------------------------------
# log_service
# ---------------------------------------------------------------------------


def test_logs_for_issuer_decline_show_issuer_response(db):
    logs = get_transaction_logs(db, "TXN-2026-001")
    events = [line.event for line in logs]
    messages = " | ".join(line.message for line in logs)

    assert [line.sequence for line in logs] == sorted(line.sequence for line in logs)
    assert "AUTH_REQUEST_SENT" in events
    assert "Issuer response received: 05." in messages
    assert "Authorization result: DECLINED (response code 05)." in messages
    # A plain issuer decline has no timeout or gateway error in its logs.
    assert "ACQUIRER_TIMEOUT" not in events
    assert not any(line.level == "ERROR" for line in logs)


def test_logs_for_gateway_timeout_show_reversal(db):
    events = [line.event for line in get_transaction_logs(db, "TXN-2026-005")]
    assert "ACQUIRER_TIMEOUT" in events
    assert "REVERSAL_SENT" in events
    assert "ISSUER_RESPONSE" not in events


def test_logs_for_duplicate_point_to_original(db):
    messages = " ".join(line.message for line in get_transaction_logs(db, "TXN-2026-008"))
    assert "TXN-2026-007" in messages


def test_logs_for_3ds_failure_never_reach_acquirer(db):
    events = [line.event for line in get_transaction_logs(db, "TXN-2026-006")]
    assert "AUTHENTICATION_FAILED" in events
    assert "AUTH_REQUEST_SENT" not in events


def test_get_logs_unknown_id_raises(db):
    with pytest.raises(TransactionNotFoundError):
        get_transaction_logs(db, "TXN-DOES-NOT-EXIST")
