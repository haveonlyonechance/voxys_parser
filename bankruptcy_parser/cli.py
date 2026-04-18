from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from loguru import logger

from .config import get_settings
from .database import init_schema
from .io_utils.excel import read_inns
from .logging_config import configure_logging
from .parsers import FedresursParser, KadArbitrParser
from .services import BankruptcyPipeline


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bankruptcy-parser",
        description="Парсинг данных о банкротстве: fedresurs.ru → kad.arbitr.ru",
    )
    p.add_argument("-i", "--input", type=Path, required=True, metavar="FILE", help="Excel-файл со списком ИНН")
    p.add_argument("--sheet", type=str, default=None, metavar="NAME", help="Имя листа (по умолчанию активный)")
    p.add_argument("--column", type=int, default=1, metavar="N", help="Колонка с ИНН, 1-индекс (default: 1)")
    p.add_argument("--no-header", action="store_true", help="Файл без заголовка")
    p.add_argument("--resume", type=int, default=None, metavar="RUN_ID", help="Продолжить существующий запуск")
    return p


async def _async_main(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(level=settings.log_level, log_file=settings.log_file)

    init_schema()

    inns = read_inns(args.input, sheet=args.sheet, column=args.column, skip_header=not args.no_header)
    if not inns:
        logger.error("В файле {} не найдено ни одного ИНН", args.input)
        return 2

    from .schemas import PermanentParserError

    try:
        async with FedresursParser(settings) as fedresurs, KadArbitrParser(settings) as kad:
            pipeline = BankruptcyPipeline(fedresurs, kad, settings=settings)
            run_id = await pipeline.run(inns, source_file=args.input, resume_run_id=args.resume)
    except PermanentParserError as exc:
        # Самый частый случай, забанены все прокси / прокси не настроены
        logger.error("Парсер не может стартовать: {}", exc)
        return 3

    logger.info("done, run_id={}", run_id)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    try:
        return asyncio.run(_async_main(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
