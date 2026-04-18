from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum


class ParserError(Exception):
    ...


class TransientParserError(ParserError):
    """
    Временная ошибка, имеет смысл повторить запрос
    """


class PermanentParserError(ParserError):
    """
    Постоянная ошибка, ретрай не поможет (данных нет, структура
    страницы изменилась и т.п)
    """


class DataNotFoundError(PermanentParserError):
    ...


@dataclass(slots=True, frozen=True)
class FedresursResult:

    inn: str
    name: str | None
    entity_guid: str
    case_number: str | None
    last_publication_date: datetime | None


@dataclass(slots=True, frozen=True)
class KadDocument:

    date: date
    title: str
    pdf_url: str | None
    court: str | None = None
    item_id: str | None = None


@dataclass(slots=True, frozen=True)
class KadResult:

    case_number: str
    case_guid: str
    documents: list[KadDocument] = field(default_factory=list)

    @property
    def latest_document(self) -> KadDocument | None:
        return max(self.documents, key=lambda d: d.date, default=None)


class PipelineStatus(str, Enum):
    OK = "ok"
    FEDRESURS_NOT_FOUND = "fedresurs_not_found"
    NO_CASE_IN_FEDRESURS = "no_case_in_fedresurs"
    KAD_NOT_FOUND = "kad_not_found"
    ERROR = "error"


@dataclass(slots=True)
class PipelineRecord:

    inn: str
    status: PipelineStatus
    fedresurs: FedresursResult | None = None
    kad: KadResult | None = None
    error: str | None = None
