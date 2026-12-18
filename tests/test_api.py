"""Tests for the HTTP endpoints, using FastAPI's TestClient (no server needed)."""


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_get_transaction(client):
    response = client.get("/transactions/TXN-2026-001")

    assert response.status_code == 200
    body = response.json()
    assert body["transaction_id"] == "TXN-2026-001"
    assert body["amount"] == "250.00"  # Decimal is sent as a string, so no rounding errors
    assert body["currency"] == "MYR"
    assert body["card_brand"] == "VISA"
    assert body["status"] == "DECLINED"
    assert body["response"] == {
        "code": "05",
        "description": "Do not honour",
        "category": "ISSUER_DECLINE",
        "source": "ISO8583",
        "is_retryable": False,
    }
    assert body["merchant"]["merchant_id"] == "MER-0001"
    assert body["terminal"]["terminal_id"] == "TID-10001"


def test_get_transaction_logs(client):
    response = client.get("/transactions/TXN-2026-001/logs")

    assert response.status_code == 200
    body = response.json()
    assert body["transaction_id"] == "TXN-2026-001"
    assert body["count"] == len(body["logs"]) > 0
    assert [line["sequence"] for line in body["logs"]] == list(range(1, body["count"] + 1))
    assert any(line["message"] == "Issuer response received: 05." for line in body["logs"])


def test_unknown_transaction_returns_404(client):
    response = client.get("/transactions/TXN-NOPE")
    assert response.status_code == 404
    assert response.json() == {"detail": "Transaction TXN-NOPE not found"}


def test_unknown_transaction_logs_return_404(client):
    assert client.get("/transactions/TXN-NOPE/logs").status_code == 404
