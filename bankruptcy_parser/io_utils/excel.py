from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from loguru import logger
from openpyxl import load_workbook

_INN_CLEAN_RE = re.compile(r"\D+")
_INN_VALID_RE = re.compile(r"^\d{10}(\d{2})?$")


def _normalize(raw: object) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    digits = _INN_CLEAN_RE.sub("", text)
    return digits if _INN_VALID_RE.match(digits) else None


def read_inns(
    path: str | Path,
    *,
    sheet: str | None = None,
    column: int = 1,
    skip_header: bool = True,
) -> list[str]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.active
        rows: Iterable = ws.iter_rows(min_col=column, max_col=column, values_only=True)

        if skip_header:
            next(iter(rows), None)

        seen: set[str] = set()
        result: list[str] = []
        skipped = 0

        for row in rows:
            raw = row[0] if row else None
            inn = _normalize(raw)
            if inn is None:
                if raw not in (None, ""):
                    skipped += 1
                continue
            if inn in seen:
                continue
            seen.add(inn)
            result.append(inn)

        if skipped:
            logger.warning("skipped {} invalid cells in {}", skipped, path)
        logger.info("loaded {} inns from {}", len(result), path)
        return result
    finally:
        wb.close()
