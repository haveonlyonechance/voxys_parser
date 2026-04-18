from __future__ import annotations

import asyncio
from collections.abc import Iterable
from pathlib import Path

from loguru import logger

from ..config import Settings, get_settings
from ..database import session_scope
from ..models import ParseRun
from ..parsers import FedresursParser, KadArbitrParser
from ..repository import BankruptcyRepository
from ..schemas import DataNotFoundError, ParserError, PipelineRecord, PipelineStatus


class BankruptcyPipeline:
    def __init__(
        self,
        fedresurs: FedresursParser,
        kad: KadArbitrParser,
        *,
        settings: Settings | None = None,
    ) -> None:
        self._fedresurs = fedresurs
        self._kad = kad
        self._settings = settings or get_settings()
        self._semaphore = asyncio.Semaphore(self._settings.max_concurrency)

    async def run(
        self,
        inns: Iterable[str],
        *,
        source_file: str | Path | None = None,
        resume_run_id: int | None = None,
    ) -> int:
        inn_list = list(inns)
        run_id = self._init_run(inn_list, source_file=source_file, resume_run_id=resume_run_id)
        pending = self._get_pending_inns(inn_list, run_id, resume_run_id)

        logger.info("[pipeline] run_id={}, inns: {}", run_id, len(pending))

        try:
            await asyncio.gather(*[self._process_one(run_id, inn) for inn in pending])
        finally:
            self._finish_run(run_id)

        return run_id

    def _init_run(
        self,
        inns: list[str],
        *,
        source_file: str | Path | None,
        resume_run_id: int | None,
    ) -> int:
        with session_scope() as session:
            repo = BankruptcyRepository(session)
            if resume_run_id is not None:
                run = session.get(ParseRun, resume_run_id)
                if run is None:
                    raise ValueError(f"ParseRun id={resume_run_id} не найден")
                return run.id
            run = repo.create_run(
                source_file=str(source_file) if source_file else None,
                total_inns=len(inns),
            )
            return run.id

    def _get_pending_inns(
        self,
        inns: list[str],
        run_id: int,
        resume_run_id: int | None,
    ) -> list[str]:
        if resume_run_id is None:
            return inns

        with session_scope() as session:
            repo = BankruptcyRepository(session)
            done = {inn for inn in inns if repo.already_processed_in_run(run_id, inn)}

        logger.info("[pipeline] resume run={}: done={}/{}", run_id, len(done), len(inns))
        return [inn for inn in inns if inn not in done]

    def _finish_run(self, run_id: int) -> None:
        with session_scope() as session:
            repo = BankruptcyRepository(session)
            run = session.get(ParseRun, run_id)
            if run is not None:
                repo.finish_run(run)
            summary = repo.count_by_status(run_id)
        logger.info("[pipeline] run={} finished: {}", run_id, summary)

    async def _process_one(self, run_id: int, inn: str) -> None:
        async with self._semaphore:
            record = await self._build_record(inn)

        try:
            await asyncio.to_thread(self._persist, run_id, record)
        except Exception:
            logger.exception("[pipeline] failed to save {}", inn)

    async def _build_record(self, inn: str) -> PipelineRecord:
        logger.info("[pipeline] {}: fedresurs...", inn)
        try:
            fed = await self._fedresurs.fetch(inn)
        except DataNotFoundError:
            return PipelineRecord(inn=inn, status=PipelineStatus.FEDRESURS_NOT_FOUND)
        except ParserError as exc:
            logger.error("[pipeline] {}: fedresurs error: {}", inn, exc)
            return PipelineRecord(inn=inn, status=PipelineStatus.ERROR, error=str(exc))
        except Exception as exc:
            logger.exception("[pipeline] {}: unexpected fedresurs error", inn)
            return PipelineRecord(inn=inn, status=PipelineStatus.ERROR, error=repr(exc))

        if not fed.case_number:
            return PipelineRecord(inn=inn, status=PipelineStatus.NO_CASE_IN_FEDRESURS, fedresurs=fed)

        logger.info("[pipeline] {} -> kad: {}", inn, fed.case_number)
        try:
            kad = await self._kad.fetch(fed.case_number)
        except DataNotFoundError:
            return PipelineRecord(inn=inn, status=PipelineStatus.KAD_NOT_FOUND, fedresurs=fed)
        except ParserError as exc:
            logger.error("[pipeline] {}: kad error: {}", inn, exc)
            return PipelineRecord(inn=inn, status=PipelineStatus.ERROR, fedresurs=fed, error=str(exc))
        except Exception as exc:
            logger.exception("[pipeline] {}: unexpected kad error", inn)
            return PipelineRecord(inn=inn, status=PipelineStatus.ERROR, fedresurs=fed, error=repr(exc))

        return PipelineRecord(inn=inn, status=PipelineStatus.OK, fedresurs=fed, kad=kad)

    @staticmethod
    def _persist(run_id: int, record: PipelineRecord) -> None:
        with session_scope() as session:
            repo = BankruptcyRepository(session)
            run = session.get(ParseRun, run_id)
            if run is None:
                raise RuntimeError(f"ParseRun id={run_id} не найден")
            repo.save_record(run, record)
