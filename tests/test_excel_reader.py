from pathlib import Path

import pytest
from openpyxl import Workbook

from bankruptcy_parser.io_utils.excel import read_inns


def _make_xlsx(path: Path, rows: list) -> None:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append([r])
    wb.save(path)


def test_reads_inns_with_header(tmp_path: Path):
    xlsx = tmp_path / "inns.xlsx"
    _make_xlsx(xlsx, ["ИНН", "231138771115", "7707083893"])
    assert read_inns(xlsx) == ["231138771115", "7707083893"]


def test_deduplicates(tmp_path: Path):
    xlsx = tmp_path / "inns.xlsx"
    _make_xlsx(xlsx, ["ИНН", "231138771115", "231138771115", "7707083893"])
    assert read_inns(xlsx) == ["231138771115", "7707083893"]


def test_skips_invalid_cells(tmp_path: Path):
    xlsx = tmp_path / "inns.xlsx"
    _make_xlsx(xlsx, ["ИНН", "231138771115", "not-an-inn", "", "123"])
    assert read_inns(xlsx) == ["231138771115"]


def test_cleans_formatting(tmp_path: Path):
    xlsx = tmp_path / "inns.xlsx"
    # Лишние пробелы / неразрывные пробелы - частая беда копипасты из веб-сайтов
    _make_xlsx(xlsx, ["ИНН", "231 138 771 115", "  7707083893  "])
    assert read_inns(xlsx) == ["231138771115", "7707083893"]


def test_no_header_mode(tmp_path: Path):
    xlsx = tmp_path / "inns.xlsx"
    _make_xlsx(xlsx, ["231138771115", "7707083893"])
    assert read_inns(xlsx, skip_header=False) == ["231138771115", "7707083893"]


def test_missing_file_raises(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        read_inns(tmp_path / "nope.xlsx")


def test_accepts_both_10_and_12_digit_inns(tmp_path: Path):
    xlsx = tmp_path / "inns.xlsx"
    _make_xlsx(xlsx, ["ИНН", "231138771115", "7707083893"])  # 12 (ФЛ) и 10 (ЮЛ)
    result = read_inns(xlsx)
    assert "231138771115" in result
    assert "7707083893" in result
