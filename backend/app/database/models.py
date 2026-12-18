"""SQLAlchemy ORM models (the equivalent of JPA @Entity classes).

Tables:
    merchants          who is accepting the payment
    terminals          the POS device or e-commerce channel used
    response_codes     reference data: what each response code means
    transactions       one row per payment attempt
    transaction_logs   step-by-step processing events for a transaction

`Mapped[...]` gives each column a Python type; `mapped_column(...)` is the
column definition (like @Column). `relationship(...)` is like @ManyToOne /
@OneToMany.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Parent class for all models. `Base.metadata` knows every table."""


class Merchant(Base):
    __tablename__ = "merchants"

    merchant_id: Mapped[str] = mapped_column(String(20), primary_key=True)  # e.g. MER-0001
    name: Mapped[str] = mapped_column(String(100))
    mcc: Mapped[str] = mapped_column(String(4))  # merchant category code
    city: Mapped[str] = mapped_column(String(60))
    country: Mapped[str] = mapped_column(String(2))  # ISO 3166 alpha-2, e.g. MY

    terminals: Mapped[list["Terminal"]] = relationship(back_populates="merchant")


class Terminal(Base):
    __tablename__ = "terminals"

    terminal_id: Mapped[str] = mapped_column(String(20), primary_key=True)  # e.g. TID-10001
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.merchant_id"))
    terminal_type: Mapped[str] = mapped_column(String(20))  # POS, SOFTPOS, ECOM
    model: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(20))  # ACTIVE, INACTIVE

    merchant: Mapped[Merchant] = relationship(back_populates="terminals")


class ResponseCode(Base):
    __tablename__ = "response_codes"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)  # "05", "GW-TIMEOUT"
    description: Mapped[str] = mapped_column(String(100))  # short label only
    category: Mapped[str] = mapped_column(String(30))  # APPROVED, ISSUER_DECLINE, ...
    source: Mapped[str] = mapped_column(String(20))  # ISO8583 or GATEWAY
    is_retryable: Mapped[bool]


class Transaction(Base):
    __tablename__ = "transactions"

    transaction_id: Mapped[str] = mapped_column(String(30), primary_key=True)  # TXN-2026-001
    merchant_id: Mapped[str] = mapped_column(ForeignKey("merchants.merchant_id"))
    terminal_id: Mapped[str] = mapped_column(ForeignKey("terminals.terminal_id"))
    transaction_type: Mapped[str] = mapped_column(String(20))  # PURCHASE
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # never use float for money
    currency: Mapped[str] = mapped_column(String(3))  # ISO 4217, e.g. MYR
    card_brand: Mapped[str] = mapped_column(String(20))  # VISA, MASTERCARD
    card_last4: Mapped[str] = mapped_column(String(4))
    entry_mode: Mapped[str] = mapped_column(String(20))  # CHIP, CONTACTLESS, ECOM
    status: Mapped[str] = mapped_column(String(20))  # APPROVED, DECLINED, FAILED
    # Nullable: e.g. a request that never got any response could have no code.
    response_code: Mapped[str | None] = mapped_column(ForeignKey("response_codes.code"))
    auth_code: Mapped[str | None] = mapped_column(String(6))  # only set when approved
    stan: Mapped[str] = mapped_column(String(6))  # system trace audit number
    rrn: Mapped[str] = mapped_column(String(12))  # retrieval reference number
    merchant_reference: Mapped[str | None] = mapped_column(String(40))  # merchant's order id
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    merchant: Mapped[Merchant] = relationship()
    terminal: Mapped[Terminal] = relationship()
    response: Mapped[ResponseCode | None] = relationship()
    logs: Mapped[list["TransactionLog"]] = relationship(
        back_populates="transaction", order_by="TransactionLog.sequence"
    )


class TransactionLog(Base):
    __tablename__ = "transaction_logs"
    __table_args__ = (UniqueConstraint("transaction_id", "sequence"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(
        ForeignKey("transactions.transaction_id"), index=True
    )
    sequence: Mapped[int]  # 1, 2, 3... order of events within the transaction
    logged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    component: Mapped[str] = mapped_column(String(30))  # POS_TERMINAL, PAYMENT_GATEWAY, ...
    level: Mapped[str] = mapped_column(String(10))  # INFO, WARN, ERROR
    event: Mapped[str] = mapped_column(String(50))  # AUTH_REQUEST_SENT, ISSUER_RESPONSE, ...
    message: Mapped[str] = mapped_column(Text)

    transaction: Mapped[Transaction] = relationship(back_populates="logs")
