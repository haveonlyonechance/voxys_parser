from datetime import date

from bankruptcy_parser.parsers.kad_arbitr import KadArbitrParser


# Реальный HTML с сайта
SAMPLE_HTML = """
<html><body>
<div class="b-chrono-item">
  <div class="b-chrono-item-header js-chrono-item-header page-break"
       data-court="KRASNODAR"
       data-id="6566d5df-33fb-44da-af57-130049fa5819"
       data-is_croc="True">
    <div class="b-case-header-info">
      <span class="b-reg-date">24.09.2025</span>
    </div>
    <div class="b-case-result">
      <a target="_blank"
         href="https://kad.arbitr.ru/Kad/PdfDocument/aaa/bbb/A32-28873-2024_20250924_Opredelenie.pdf">
        <i class="b-icon pdf"><i></i></i>
        О завершении реализации имущества гражданина и освобождении гражданина от исполнения обязательств
      </a>
    </div>
  </div>
</div>

<div class="b-chrono-item">
  <div class="b-chrono-item-header js-chrono-item-header"
       data-court="MOSKVA"
       data-id="aaaa0000-33fb-44da-af57-130049fa0000">
    <span class="b-reg-date">10.03.2025</span>
    <div class="b-case-result">
      <a href="https://kad.arbitr.ru/Kad/PdfDocument/xxx/yyy/doc.pdf">
        <i class="b-icon pdf"><i></i></i>
        Определение о принятии заявления
      </a>
    </div>
  </div>
</div>

<!-- без ссылки должно - быть отфильтровано -->
<div class="b-chrono-item-header js-chrono-item-header" data-id="nolink">
  <span class="b-reg-date">01.01.2025</span>
  <div class="b-case-result"></div>
</div>

<!-- невалидная дата - тоже отфильтровывается -->
<div class="b-chrono-item-header js-chrono-item-header" data-id="bad-date">
  <span class="b-reg-date">лёд</span>
  <div class="b-case-result">
    <a href="http://x"><i class="b-icon pdf"><i></i></i>Что-то</a>
  </div>
</div>
</body></html>
"""


def test_parses_two_valid_documents():
    docs = KadArbitrParser._parse_card(SAMPLE_HTML)
    assert len(docs) == 2


def test_first_document_fields():
    docs = KadArbitrParser._parse_card(SAMPLE_HTML)
    doc = docs[0]
    assert doc.date == date(2025, 9, 24)
    assert doc.court == "KRASNODAR"
    assert doc.item_id == "6566d5df-33fb-44da-af57-130049fa5819"
    assert "завершении реализации" in doc.title
    assert doc.pdf_url is not None
    assert doc.pdf_url.endswith("Opredelenie.pdf")


def test_title_strips_inner_icon_markup():
    docs = KadArbitrParser._parse_card(SAMPLE_HTML)
    for doc in docs:
        assert "<" not in doc.title
        assert "b-icon" not in doc.title


def test_returns_empty_on_empty_html():
    assert KadArbitrParser._parse_card("<html></html>") == []
