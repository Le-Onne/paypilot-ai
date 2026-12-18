"""Aggregate numbers for the dashboard's overview page.

GROUP BY queries do the counting in the database (like a JPQL aggregate
query). Only the per-day series is grouped in Python, because date functions
differ between PostgreSQL and SQLite and the table is small.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.database.models import Merchant, ResponseCode, Transaction

FAILED_STATUSES = ("DECLINED", "FAILED")


class CountRow(BaseModel):
    key: str
    label: str
    count: int
    amount: Decimal


class ResponseCodeRow(BaseModel):
    code: str
    description: str
    category: str
    count: int


class MerchantRow(BaseModel):
    merchant_id: str
    name: str
    total: int
    failed: int
    failure_rate: float


class DayRow(BaseModel):
    date: str  # YYYY-MM-DD (the date of created_at as the database returns it; UTC on PostgreSQL)
    approved: int
    declined: int
    failed: int


class Overview(BaseModel):
    total: int
    approved: int
    declined: int
    failed: int
    approval_rate: float  # approved / total
    currency: str | None  # set when every transaction uses the same currency
    total_amount: Decimal
    failed_amount: Decimal  # value of the payments that did not go through
    first_at: str | None
    last_at: str | None
    by_status: list[CountRow]
    by_category: list[CountRow]  # failed payments only, by response-code category
    top_response_codes: list[ResponseCodeRow]  # failed payments only
    by_merchant: list[MerchantRow]
    by_entry_mode: list[MerchantRow]  # same shape: key in merchant_id, label in name
    by_day: list[DayRow]


def _label(text: str) -> str:
    return text.replace("_", " ").capitalize()


def overview(db: Session) -> Overview:
    failed = Transaction.status.in_(FAILED_STATUSES)
    is_failed = case((failed, 1), else_=0)

    status_rows = db.execute(
        select(Transaction.status, func.count(), func.coalesce(func.sum(Transaction.amount), 0))
        .group_by(Transaction.status)
        .order_by(func.count().desc())
    ).all()
    counts = {status: n for status, n, _ in status_rows}
    total = sum(counts.values())

    currencies = db.scalars(select(Transaction.currency).distinct()).all()
    total_amount = sum((Decimal(a) for _, _, a in status_rows), Decimal(0))
    failed_amount = sum((Decimal(a) for s, _, a in status_rows if s in FAILED_STATUSES), Decimal(0))

    category_rows = db.execute(
        select(ResponseCode.category, func.count(), func.coalesce(func.sum(Transaction.amount), 0))
        .join(Transaction.response)
        .where(failed)
        .group_by(ResponseCode.category)
        .order_by(func.count().desc(), ResponseCode.category)
    ).all()

    code_rows = db.execute(
        select(ResponseCode.code, ResponseCode.description, ResponseCode.category, func.count())
        .join(Transaction.response)
        .where(failed)
        .group_by(ResponseCode.code, ResponseCode.description, ResponseCode.category)
        .order_by(func.count().desc(), ResponseCode.code)
        .limit(10)
    ).all()

    merchant_rows = db.execute(
        select(Merchant.merchant_id, Merchant.name, func.count(), func.sum(is_failed))
        .join(Transaction.merchant)
        .group_by(Merchant.merchant_id, Merchant.name)
        .order_by(func.count().desc(), Merchant.name)
    ).all()

    entry_rows = db.execute(
        select(Transaction.entry_mode, func.count(), func.sum(is_failed))
        .group_by(Transaction.entry_mode)
        .order_by(func.count().desc(), Transaction.entry_mode)
    ).all()

    days: dict[str, dict[str, int]] = defaultdict(lambda: {"APPROVED": 0, "DECLINED": 0, "FAILED": 0})
    first_at = last_at = None
    for created_at, status in db.execute(select(Transaction.created_at, Transaction.status)).all():
        days[created_at.date().isoformat()][status] = days[created_at.date().isoformat()].get(status, 0) + 1
        first_at = created_at if first_at is None or created_at < first_at else first_at
        last_at = created_at if last_at is None or created_at > last_at else last_at

    def rate(part: int, whole: int) -> float:
        return round(part / whole, 4) if whole else 0.0

    return Overview(
        total=total,
        approved=counts.get("APPROVED", 0),
        declined=counts.get("DECLINED", 0),
        failed=counts.get("FAILED", 0),
        approval_rate=rate(counts.get("APPROVED", 0), total),
        currency=currencies[0] if len(currencies) == 1 else None,
        total_amount=total_amount,
        failed_amount=failed_amount,
        first_at=first_at.isoformat() if first_at else None,
        last_at=last_at.isoformat() if last_at else None,
        by_status=[CountRow(key=s, label=_label(s), count=n, amount=Decimal(a)) for s, n, a in status_rows],
        by_category=[CountRow(key=c, label=_label(c), count=n, amount=Decimal(a)) for c, n, a in category_rows],
        top_response_codes=[
            ResponseCodeRow(code=c, description=d, category=cat, count=n) for c, d, cat, n in code_rows
        ],
        by_merchant=[
            MerchantRow(merchant_id=m, name=name, total=n, failed=int(f or 0), failure_rate=rate(int(f or 0), n))
            for m, name, n, f in merchant_rows
        ],
        by_entry_mode=[
            MerchantRow(merchant_id=e, name=_label(e), total=n, failed=int(f or 0), failure_rate=rate(int(f or 0), n))
            for e, n, f in entry_rows
        ],
        by_day=[
            DayRow(date=d, approved=v["APPROVED"], declined=v["DECLINED"], failed=v["FAILED"])
            for d, v in sorted(days.items())
        ],
    )
