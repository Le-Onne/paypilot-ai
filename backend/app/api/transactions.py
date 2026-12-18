"""HTTP endpoints for transactions (like a Spring @RestController)."""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    TransactionLogOut,
    TransactionLogsOut,
    TransactionOut,
    TransactionPageOut,
    TransactionSummaryOut,
)
from app.database.connection import get_db
from app.services import log_service, transaction_service

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=TransactionPageOut)
def list_transactions(
    status: Literal["APPROVED", "DECLINED", "FAILED"] | None = None,
    q: str | None = Query(None, description="Search the id, response code, merchant name or merchant reference"),
    category: str | None = Query(None, description="Response-code category, e.g. ISSUER_DECLINE"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> TransactionPageOut:
    """List transactions, oldest first, with optional filters (used by the dashboard)."""
    total, rows = transaction_service.list_transactions(db, status=status, search=q, category=category, limit=limit, offset=offset)
    items = [
        TransactionSummaryOut(
            transaction_id=t.transaction_id,
            created_at=t.created_at,
            amount=t.amount,
            currency=t.currency,
            card_brand=t.card_brand,
            card_last4=t.card_last4,
            entry_mode=t.entry_mode,
            status=t.status,
            response_code=t.response_code,
            response_description=t.response.description if t.response else None,
            response_category=t.response.category if t.response else None,
            merchant_name=t.merchant.name,
        )
        for t in rows
    ]
    return TransactionPageOut(total=total, limit=limit, offset=offset, items=items)


@router.get("/{transaction_id}", response_model=TransactionOut)
def get_transaction(transaction_id: str, db: Session = Depends(get_db)) -> TransactionOut:
    """Get one transaction with its merchant, terminal and response code."""
    transaction = transaction_service.get_transaction(db, transaction_id)
    return TransactionOut.model_validate(transaction)


@router.get("/{transaction_id}/logs", response_model=TransactionLogsOut)
def get_transaction_logs(transaction_id: str, db: Session = Depends(get_db)) -> TransactionLogsOut:
    """Get a transaction's processing logs in the order they happened."""
    logs = log_service.get_transaction_logs(db, transaction_id)
    return TransactionLogsOut(
        transaction_id=transaction_id,
        count=len(logs),
        logs=[TransactionLogOut.model_validate(line) for line in logs],
    )
