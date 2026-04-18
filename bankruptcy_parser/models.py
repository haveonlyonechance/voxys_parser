from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    ...

class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    inn: Mapped[str] = mapped_column(String(12), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    snapshots: Mapped[list["FedresursSnapshot"]] = relationship(
        back_populates="company",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Company inn={self.inn!r} name={self.name!r}>"


class ParseRun(Base):

    __tablename__ = "parse_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    total_inns: Mapped[int] = mapped_column(default=0)
    source_file: Mapped[str | None] = mapped_column(String(512))

    snapshots: Mapped[list["FedresursSnapshot"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )


class FedresursSnapshot(Base):
    """
    Результат парсинга для пары (компания, запуск)
    Хранит и данные с fedresurs (дело/дата), и последний документ из kad.arbitr
    в денормализованном виде
    """

    __tablename__ = "fedresurs_snapshots"
    __table_args__ = (
        UniqueConstraint("company_id", "run_id", name="uq_snapshot_company_run"),
        Index("ix_snapshot_case_number", "case_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    run_id: Mapped[int] = mapped_column(ForeignKey("parse_runs.id", ondelete="CASCADE"))

    entity_guid: Mapped[str | None] = mapped_column(String(64))
    case_number: Mapped[str | None] = mapped_column(String(64))
    last_publication_date: Mapped[datetime | None] = mapped_column(DateTime)

    last_document_date: Mapped[date | None] = mapped_column(Date)
    last_document_title: Mapped[str | None] = mapped_column(Text)
    last_document_url: Mapped[str | None] = mapped_column(Text)
    last_document_court: Mapped[str | None] = mapped_column(String(64))

    status: Mapped[str] = mapped_column(String(32))    # значения PipelineStatus
    error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    company: Mapped[Company] = relationship(back_populates="snapshots")
    run: Mapped[ParseRun] = relationship(back_populates="snapshots")
