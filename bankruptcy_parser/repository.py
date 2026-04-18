from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Company, FedresursSnapshot, ParseRun
from .schemas import PipelineRecord, PipelineStatus


class BankruptcyRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def create_run(self, source_file: str | None, total_inns: int) -> ParseRun:
        run = ParseRun(source_file=source_file, total_inns=total_inns)
        self._session.add(run)
        self._session.flush()
        return run

    def finish_run(self, run: ParseRun) -> None:
        run.finished_at = datetime.now()
        self._session.flush()

    def get_or_create_company(self, inn: str, name: str | None = None) -> Company:
        company = self._session.execute(
            select(Company).where(Company.inn == inn)
        ).scalar_one_or_none()

        if company is None:
            company = Company(inn=inn, name=name)
            self._session.add(company)
            self._session.flush()
        elif name and company.name != name:
            company.name = name
            self._session.flush()
        return company

    def already_processed_in_run(self, run_id: int, inn: str) -> bool:
        stmt = (
            select(FedresursSnapshot.id)
            .join(Company, Company.id == FedresursSnapshot.company_id)
            .where(FedresursSnapshot.run_id == run_id, Company.inn == inn)
            .limit(1)
        )
        return self._session.execute(stmt).first() is not None

    def save_record(self, run: ParseRun, record: PipelineRecord) -> FedresursSnapshot:
        name = record.fedresurs.name if record.fedresurs else None
        company = self.get_or_create_company(record.inn, name=name)

        latest = record.kad.latest_document if record.kad else None

        snapshot = FedresursSnapshot(
            company_id=company.id,
            run_id=run.id,
            status=record.status.value,
            error=record.error,
            entity_guid=record.fedresurs.entity_guid if record.fedresurs else None,
            case_number=record.fedresurs.case_number if record.fedresurs else None,
            last_publication_date=(
                record.fedresurs.last_publication_date if record.fedresurs else None
            ),
            last_document_date=latest.date if latest else None,
            last_document_title=latest.title if latest else None,
            last_document_url=latest.pdf_url if latest else None,
            last_document_court=latest.court if latest else None,
        )
        self._session.add(snapshot)
        self._session.flush()
        return snapshot

    def count_by_status(self, run_id: int) -> dict[str, int]:
        stmt = select(FedresursSnapshot.status).where(FedresursSnapshot.run_id == run_id)
        rows = self._session.execute(stmt).scalars().all()
        summary: dict[str, int] = {s.value: 0 for s in PipelineStatus}
        for status in rows:
            summary[status] = summary.get(status, 0) + 1
        return summary
