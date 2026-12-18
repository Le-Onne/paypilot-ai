"""Response shapes for the API (like DTOs in a Spring app).

Pydantic validates and serialises these to JSON. `from_attributes=True` lets
us build them straight from SQLAlchemy objects.
"""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MerchantOut(ApiModel):
    merchant_id: str
    name: str
    mcc: str
    city: str
    country: str


class TerminalOut(ApiModel):
    terminal_id: str
    terminal_type: str
    model: str
    status: str


class ResponseCodeOut(ApiModel):
    code: str
    description: str
    category: str
    source: str
    is_retryable: bool


class TransactionOut(ApiModel):
    transaction_id: str
    transaction_type: str
    amount: Decimal
    currency: str
    card_brand: str
    card_last4: str
    entry_mode: str
    status: str
    response_code: str | None
    auth_code: str | None
    stan: str
    rrn: str
    merchant_reference: str | None
    created_at: datetime
    merchant: MerchantOut
    terminal: TerminalOut
    response: ResponseCodeOut | None


class TransactionLogOut(ApiModel):
    sequence: int
    logged_at: datetime
    component: str
    level: str
    event: str
    message: str


class TransactionLogsOut(BaseModel):
    transaction_id: str
    count: int
    logs: list[TransactionLogOut]


class TransactionSummaryOut(BaseModel):
    """One row of the transaction list (flattened, so a table can show it directly)."""

    transaction_id: str
    created_at: datetime
    amount: Decimal
    currency: str
    card_brand: str
    card_last4: str
    entry_mode: str
    status: str
    response_code: str | None
    response_description: str | None
    response_category: str | None
    merchant_name: str


class TransactionPageOut(BaseModel):
    total: int  # rows matching the filters, before limit/offset
    limit: int
    offset: int
    items: list[TransactionSummaryOut]
