from __future__ import annotations

from datetime import datetime

from bankruptcy_parser.parsers.fedresurs.parser import FedresursParser

extract = FedresursParser._extract_case_and_last_date


def test_empty_response():
    assert extract({}) == (None, None)


def test_no_cases():
    assert extract({"legalCases": []}) == (None, None)


def test_case_without_publications():
    assert extract({
        "legalCases": [{"number": "A40-1/2024", "lastPublications": []}]
    }) == ("A40-1/2024", None)


def test_picks_max_date_across_publications():
    case, dt = extract({
        "legalCases": [{
            "number": "A40-123/2024",
            "lastPublications": [
                {"datePublish": "2024-01-15T10:00:00Z"},
                {"datePublish": "2024-03-20T10:00:00Z"},
                {"datePublish": "2024-02-10T10:00:00Z"},
            ],
        }]
    })
    assert case == "A40-123/2024"
    assert dt is not None
    assert dt.month == 3 and dt.day == 20


def test_skips_null_dates():
    case, dt = extract({
        "legalCases": [{
            "number": "A40-1/2024",
            "lastPublications": [
                {"datePublish": None},
                {"datePublish": "2024-05-01T00:00:00Z"},
            ],
        }]
    })
    assert case == "A40-1/2024"
    assert isinstance(dt, datetime)
    assert dt.month == 5


def test_invalid_date_format_returns_none_for_date():
    # ValueError на fromisoformat не должен ломать весь пайплайн
    case, dt = extract({
        "legalCases": [{
            "number": "A40-1/2024",
            "lastPublications": [{"datePublish": "not-a-date"}],
        }]
    })
    assert case == "A40-1/2024"
    assert dt is None


def test_only_first_case_used():
    case, _ = extract({
        "legalCases": [
            {"number": "FIRST", "lastPublications": []},
            {"number": "SECOND", "lastPublications": []},
        ]
    })
    assert case == "FIRST"
