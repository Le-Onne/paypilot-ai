"""Business logic for reading transaction processing logs."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import TransactionLog
from app.services.transaction_service import TransactionNotFoundError, transaction_exists


def get_transaction_logs(db: Session, transaction_id: str) -> list[TransactionLog]:
    """Return a transaction's log lines in the order they happened.

    Raises TransactionNotFoundError if the transaction doesn't exist, so callers
    can tell "unknown transaction" apart from "transaction with no logs".
    """
    if not transaction_exists(db, transaction_id):
        raise TransactionNotFoundError(transaction_id)

    query = (
        select(TransactionLog)
        .where(TransactionLog.transaction_id == transaction_id)
        .order_by(TransactionLog.sequence)
    )
    return list(db.scalars(query))
