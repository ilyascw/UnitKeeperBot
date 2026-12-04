from __future__ import annotations

import os
from decimal import Decimal
from uuid import uuid4

import pytest
from db.database import Base
from db.enums import Weekday
from db.models import Balance, BalanceTransaction, Group, GroupMembership, User
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from unitkeeper_backend.application.balances.service import BalanceService
from unitkeeper_backend.infrastructure.db.session import build_session_maker
from unitkeeper_backend.infrastructure.uow.sqlalchemy import SqlAlchemyUnitOfWork


@pytest.mark.asyncio
async def test_transfer_rolls_back_balances_when_ledger_rejects_second_entry() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run the PostgreSQL transfer test")

    schema = f"transfer_test_{uuid4().hex}"
    engine = create_async_engine(
        database_url, connect_args={"server_settings": {"search_path": schema}}
    )
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {schema}"))
            await connection.run_sync(Base.metadata.create_all)
            # Accept the sender's entry and fail when the recipient's entry is written.
            await connection.execute(
                text(
                    "ALTER TABLE balance_transactions ADD CONSTRAINT reject_recipient_entry "
                    "CHECK (user_id <> 2)"
                )
            )

        session_maker = build_session_maker(engine)
        original_balances = {1: Decimal("10.00"), 2: Decimal("0.00")}
        async with session_maker() as session:
            sender, recipient = User(id=1), User(id=2)
            group = Group(
                id=1,
                name="Transfer test",
                owner=sender,
                join_secret="test-only",
                sprint_start_weekday=Weekday.MONDAY,
                sprint_duration_days=7,
            )
            session.add(group)
            for user in (sender, recipient):
                session.add(GroupMembership(group=group, user=user))
                session.add(
                    Balance(group=group, user=user, current_balance=original_balances[user.id])
                )
            await session.commit()

        async with session_maker() as session:
            uow = SqlAlchemyUnitOfWork(session)
            with pytest.raises(IntegrityError, match="reject_recipient_entry"):
                await BalanceService(uow=uow).transfer(
                    sender_user_id=1, recipient_user_id=2, amount=Decimal("3.00")
                )
            await uow.rollback()

        async with session_maker() as session:
            balances = await session.execute(select(Balance.user_id, Balance.current_balance))
            assert await session.scalar(select(func.count()).select_from(BalanceTransaction)) == 0
            assert dict(balances.tuples().all()) == original_balances
    finally:
        try:
            async with engine.begin() as connection:
                await connection.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        finally:
            await engine.dispose()
