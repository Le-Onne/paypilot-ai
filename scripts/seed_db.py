"""Create the database tables and load the synthetic data.

WARNING: this drops and recreates all PayPilot tables every time, so the
database always matches the scenarios exactly. It is a simulation database,
never point it at anything real.

Usage (from the paypilot-ai/ folder, with Postgres running):
    python scripts/seed_db.py
    python scripts/seed_db.py --extra 50
    python scripts/seed_db.py --if-empty   # only load data into an empty database (Docker start-up)
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

# Make `import app...` work when this file is run as a script.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy.orm import Session  # noqa: E402

from app.database.models import (  # noqa: E402
    Base,
    Merchant,
    ResponseCode,
    Terminal,
    Transaction,
    TransactionLog,
)
from scripts.generate_data import build_dataset  # noqa: E402


def load_dataset(session: Session, dataset: dict) -> None:
    """Insert a dataset from build_dataset() into the database and commit.

    Parents are added before children so foreign keys are always satisfied.
    """
    session.add_all(Merchant(**row) for row in dataset["merchants"])
    session.add_all(Terminal(**row) for row in dataset["terminals"])
    session.add_all(ResponseCode(**row) for row in dataset["response_codes"])
    session.flush()  # send the reference data first

    session.add_all(
        Transaction(
            **{**row, "amount": Decimal(row["amount"]), "created_at": datetime.fromisoformat(row["created_at"])}
        )
        for row in dataset["transactions"]
    )
    session.flush()

    session.add_all(
        TransactionLog(**{**row, "logged_at": datetime.fromisoformat(row["logged_at"])})
        for row in dataset["transaction_logs"]
    )
    session.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--extra", type=int, default=30, help="number of random background transactions")
    parser.add_argument("--seed", type=int, default=42, help="random seed (same seed = same data)")
    parser.add_argument("--if-empty", action="store_true",
                        help="do nothing if the database already has transactions (keeps existing data)")
    args = parser.parse_args()

    # Imported here so --help works even if the database isn't configured.
    from sqlalchemy import func, inspect, select

    from app.database.connection import SessionLocal, engine

    print(f"Connecting to {engine.url.render_as_string(hide_password=True)}")
    if args.if_empty and inspect(engine).has_table(Transaction.__tablename__):
        with SessionLocal() as session:
            count = session.scalar(select(func.count()).select_from(Transaction)) or 0
        if count:
            print(f"Database already has {count} transactions; leaving it as it is.")
            return
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    dataset = build_dataset(extra=args.extra, seed=args.seed)
    with SessionLocal() as session:
        load_dataset(session, dataset)

    print(
        f"Loaded {len(dataset['merchants'])} merchants, {len(dataset['terminals'])} terminals, "
        f"{len(dataset['response_codes'])} response codes, {len(dataset['transactions'])} transactions, "
        f"{len(dataset['transaction_logs'])} log lines."
    )
    print("Try it: GET http://127.0.0.1:8000/transactions/TXN-2026-001")


if __name__ == "__main__":
    main()
