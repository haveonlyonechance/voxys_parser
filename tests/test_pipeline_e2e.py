from __future__ import annotations

import asyncio
from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from bankruptcy_parser import database
from bankruptcy_parser.models import Base, FedresursSnapshot
from bankruptcy_parser.schemas import (
    DataNotFoundError,
    FedresursResult,
    KadDocument,
    KadResult,
    TransientParserError,
)
from bankruptcy_parser.services.pipeline import BankruptcyPipeline


@pytest.fixture()
def memory_db(monkeypatch, tmp_path):
    db_url = f"sqlite:///{tmp_path / 'test.db'}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    monkeypatch.setattr(database, "_engine", engine)
    monkeypatch.setattr(database, "_SessionLocal", SessionLocal)
    yield engine


def _fed_result(inn: str, case: str | None) -> FedresursResult:
    return FedresursResult(
        inn=inn,
        name=f"Субъект {inn}",
        entity_guid=f"guid-{inn}",
        case_number=case,
        last_publication_date=datetime(2025, 9, 24) if case else None,
    )


def _kad_result(case: str) -> KadResult:
    return KadResult(
        case_number=case,
        case_guid=f"cg-{case}",
        documents=[
            KadDocument(
                date=date(2025, 9, 24),
                title="Определение",
                pdf_url="https://x/doc.pdf",
            ),
        ],
    )


async def test_pipeline_happy_path(memory_db):
    fedresurs = MagicMock()
    fedresurs.fetch = AsyncMock(return_value=_fed_result("7707083893", "А40-1/2024"))
    kad = MagicMock()
    kad.fetch = AsyncMock(return_value=_kad_result("А40-1/2024"))

    pipeline = BankruptcyPipeline(fedresurs, kad)
    run_id = await pipeline.run(["7707083893"])

    fedresurs.fetch.assert_awaited_once_with("7707083893")
    kad.fetch.assert_awaited_once_with("А40-1/2024")

    with database.session_scope() as s:
        snap = s.query(FedresursSnapshot).one()
        assert snap.status == "ok"
        assert snap.case_number == "А40-1/2024"
        assert snap.last_document_title is not None


async def test_kad_not_called_when_fedresurs_missing(memory_db):
    fedresurs = MagicMock()
    fedresurs.fetch = AsyncMock(side_effect=DataNotFoundError("нет ИНН"))
    kad = MagicMock()
    kad.fetch = AsyncMock()

    await BankruptcyPipeline(fedresurs, kad).run(["000000000000"])

    fedresurs.fetch.assert_awaited_once()
    kad.fetch.assert_not_called()

    with database.session_scope() as s:
        snap = s.query(FedresursSnapshot).one()
        assert snap.status == "fedresurs_not_found"


async def test_kad_not_called_when_no_case(memory_db):
    """fedresurs нашёл субъекта, но дела о банкротстве нет"""
    fedresurs = MagicMock()
    fedresurs.fetch = AsyncMock(return_value=_fed_result("7707083893", None))
    kad = MagicMock()
    kad.fetch = AsyncMock()

    await BankruptcyPipeline(fedresurs, kad).run(["7707083893"])

    kad.fetch.assert_not_called()
    with database.session_scope() as s:
        snap = s.query(FedresursSnapshot).one()
        assert snap.status == "no_case_in_fedresurs"


async def test_one_failure_does_not_abort_the_batch(memory_db):
    async def fed_side_effect(inn: str):
        if inn == "BAD":
            raise TransientParserError("boom")
        return _fed_result(inn, "А40-1/2024")

    fedresurs = MagicMock()
    fedresurs.fetch = AsyncMock(side_effect=fed_side_effect)
    kad = MagicMock()
    kad.fetch = AsyncMock(return_value=_kad_result("А40-1/2024"))

    await BankruptcyPipeline(fedresurs, kad).run(["7707083893", "BAD", "231138771115"])

    with database.session_scope() as s:
        rows = s.query(FedresursSnapshot).all()
        statuses = sorted(r.status for r in rows)
        assert statuses == ["error", "ok", "ok"]


async def test_resume_skips_done_inns(memory_db):
    fed_calls: list[str] = []

    async def fed_side_effect(inn: str):
        fed_calls.append(inn)
        return _fed_result(inn, "А40-1/2024")

    fedresurs = MagicMock()
    fedresurs.fetch = AsyncMock(side_effect=fed_side_effect)
    kad = MagicMock()
    kad.fetch = AsyncMock(return_value=_kad_result("А40-1/2024"))

    pipeline = BankruptcyPipeline(fedresurs, kad)
    run_id = await pipeline.run(["7707083893"])

    # Вторая запускаем с resume - на вход ДВА ИНН, один уже обработан
    fed_calls.clear()
    await pipeline.run(["7707083893", "231138771115"], resume_run_id=run_id)

    assert fed_calls == ["231138771115"]
