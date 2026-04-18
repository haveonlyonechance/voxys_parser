from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bankruptcy_parser.models import Base, Company, FedresursSnapshot
from bankruptcy_parser.repository import BankruptcyRepository
from bankruptcy_parser.schemas import (
    FedresursResult,
    KadDocument,
    KadResult,
    PipelineRecord,
    PipelineStatus,
)


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _sample_record(inn: str) -> PipelineRecord:
    fed = FedresursResult(
        inn=inn,
        name="ООО «Ромашка»",
        entity_guid="guid-1",
        case_number="А32-28873/2024",
        last_publication_date=datetime(2025, 9, 24, 10, 0, 0),
    )
    kad = KadResult(
        case_number="А32-28873/2024",
        case_guid="case-guid-1",
        documents=[
            KadDocument(
                date=date(2025, 9, 24),
                title="Определение",
                pdf_url="https://example/doc.pdf",
                court="KRASNODAR",
                item_id="doc-1",
            ),
            KadDocument(
                date=date(2025, 3, 10),
                title="О принятии заявления",
                pdf_url=None,
                court="KRASNODAR",
                item_id="doc-2",
            ),
        ],
    )
    return PipelineRecord(inn=inn, status=PipelineStatus.OK, fedresurs=fed, kad=kad)


def test_save_record_persists_full_tree(session: Session):
    repo = BankruptcyRepository(session)
    run = repo.create_run(source_file="inns.xlsx", total_inns=1)
    repo.save_record(run, _sample_record("7707083893"))
    session.commit()

    # Повторная загрузка
    company = session.query(Company).filter_by(inn="7707083893").one()
    assert company.name == "ООО «Ромашка»"

    snapshot = session.query(FedresursSnapshot).one()
    assert snapshot.case_number == "А32-28873/2024"
    assert snapshot.status == "ok"

    assert snapshot.last_document_date == date(2025, 9, 24)
    assert snapshot.last_document_title == "Определение"
    assert snapshot.last_document_url == "https://example/doc.pdf"
    assert snapshot.last_document_court == "KRASNODAR"


def test_unique_constraint_inn_plus_run(session: Session):
    repo = BankruptcyRepository(session)
    run = repo.create_run(source_file=None, total_inns=1)
    repo.save_record(run, _sample_record("7707083893"))
    session.commit()

    # Повторное сохранение в том же run_id нарушит UniqueConstraint
    with pytest.raises(IntegrityError):
        repo.save_record(run, _sample_record("7707083893"))
        session.commit()


def test_resume_skips_already_processed(session: Session):
    repo = BankruptcyRepository(session)
    run = repo.create_run(source_file=None, total_inns=2)
    repo.save_record(run, _sample_record("7707083893"))
    session.commit()

    assert repo.already_processed_in_run(run.id, "7707083893") is True
    assert repo.already_processed_in_run(run.id, "231138771115") is False


def test_count_by_status(session: Session):
    repo = BankruptcyRepository(session)
    run = repo.create_run(source_file=None, total_inns=3)

    repo.save_record(run, _sample_record("7707083893"))
    repo.save_record(run, PipelineRecord(
        inn="231138771115",
        status=PipelineStatus.FEDRESURS_NOT_FOUND,
    ))
    session.commit()

    summary = repo.count_by_status(run.id)
    assert summary["ok"] == 1
    assert summary["fedresurs_not_found"] == 1
    assert summary["kad_not_found"] == 0


def test_kad_result_latest_document_helper():
    kad = KadResult(
        case_number="А1",
        case_guid="g",
        documents=[
            KadDocument(date=date(2024, 1, 1), title="a", pdf_url=None),
            KadDocument(date=date(2025, 9, 24), title="b", pdf_url=None),
            KadDocument(date=date(2023, 5, 5), title="c", pdf_url=None),
        ],
    )
    latest = kad.latest_document
    assert latest is not None
    assert latest.date == date(2025, 9, 24)
    assert latest.title == "b"
