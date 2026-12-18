"""Business logic for reading transactions.

Services take a database Session and return ORM objects. They don't know
about HTTP: the API layer turns their results (and errors) into responses.
Phase 3 will reuse these same functions as the AI's `get_transaction` tool.
"""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database.models import Merchant, ResponseCode, Transaction


class TransactionNotFoundError(Exception):
    """Raised when no transaction has the requested id (mapped to HTTP 404)."""

    def __init__(self, transaction_id: str):
        super().__init__(f"Transaction {transaction_id} not found")
        self.transaction_id = transaction_id


def get_transaction(db: Session, transaction_id: str) -> Transaction:
    """Return one transaction with its merchant, terminal and response code loaded."""
    query = (
        select(Transaction)
        .where(Transaction.transaction_id == transaction_id)
        # Load related rows in the same SQL query (JOIN), like JPA's JOIN FETCH.
        .options(
            joinedload(Transaction.merchant),
            joinedload(Transaction.terminal),
            joinedload(Transaction.response),
        )
    )
    transaction = db.scalars(query).one_or_none()
    if transaction is None:
        raise TransactionNotFoundError(transaction_id)
    return transaction


def transaction_exists(db: Session, transaction_id: str) -> bool:
    return db.get(Transaction, transaction_id) is not None


def list_transactions(
    db: Session,
    status: str | None = None,
    search: str | None = None,
    category: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[Transaction]]:
    """Return (total matching, one page of transactions), oldest first.

    `search` matches the transaction id, response code, merchant name or
    merchant reference (case-insensitive). `category` filters on the response
    code's category, e.g. ISSUER_DECLINE.
    """
    query = select(Transaction).join(Transaction.merchant).outerjoin(Transaction.response)
    if status:
        query = query.where(Transaction.status == status.upper())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(
            or_(
                Transaction.transaction_id.ilike(pattern),
                Transaction.response_code.ilike(pattern),
                Merchant.name.ilike(pattern),
                Transaction.merchant_reference.ilike(pattern),
            )
        )
    if category:
        query = query.where(ResponseCode.category == category.upper())
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = (
        query.options(joinedload(Transaction.merchant), joinedload(Transaction.response))
        .order_by(Transaction.created_at, Transaction.transaction_id)
        .limit(limit)
        .offset(offset)
    )
    return total, list(db.scalars(page))
