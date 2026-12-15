# -*- coding: utf-8 -*-
import pytest

from conftest import (
    ADMRUL_SEARCH_XML, AUTH_FAIL_XML, EMPTY_SEARCH_XML, GENERIC_LIST_XML, HTML_ERROR,
    LAW_BODY_XML, LAW_SEARCH_XML, OLD_NEW_XML, THREE_TIER_XML,
)
from lawcheck import xmlparse as X


def test_parse_xml_strips_declaration_and_controls():
    root = X.parse_xml('<?xml version="1.0" encoding="UTF-8"?><a>\x0c<b>1</b></a>')
    assert root is not None
    assert root.find("b").text == "1"


def test_parse_xml_invalid_returns_none():
    assert X.parse_xml("<a><b>1</a>") is None


def test_parse_search_law_items():
    parsed = X.parse_search(LAW_SEARCH_XML, "law")
    assert parsed["error"] is None
    assert parsed["total_count"] == 2
    first, second = parsed["items"]
    assert first["name"] == "개인정보 보호법"
    assert first["law_id"] == "011357"
    assert first["mst"] == "283333"
    assert first["enforce_date"] == "20240915"
    assert first["dept"] == "개인정보보호위원회"
    assert second["name"] == "개인정보 보호법 시행령"


def test_parse_search_empty():
    parsed = X.parse_search(EMPTY_SEARCH_XML, "law")
    assert parsed["items"] == []
    assert parsed["error"] == "검색결과 없음"


def test_parse_search_admrul():
    parsed = X.parse_search(ADMRUL_SEARCH_XML, "admrul")
    assert parsed["items"][0]["name"] == "문화체육관광부 정보화업무 규정"
    assert parsed["items"][0]["target"] == "admrul"


def test_parse_search_auth_failure_envelope():
    parsed = X.parse_search(AUTH_FAIL_XML, "law")
    assert parsed["items"] == []
    assert parsed["error"]


def test_parse_search_html_returns_error():
    parsed = X.parse_search(HTML_ERROR, "law")
    assert parsed["items"] == []
    assert parsed["error"]


def test_parse_law_body_structure():
    body = X.parse_law_body(LAW_BODY_XML)
    assert body["error"] is None
    assert body["law_name"] == "개인정보 보호법"
    assert body["basic"]["시행일자"] == "20240915"
    assert [a["no"] for a in body["articles"]] == ["제1조", "제29조", "제30조"]
    art29 = X.find_article(body["articles"], 29)
    assert art29["title"] == "안전성 확보조치"
    assert art29["changed"] == "Y"
    assert len(art29["hang"]) == 2
    assert art29["hang"][0]["ho"][1]["no"] == "2"
    assert "제2항" in art29["text"]
    assert body["addenda"][0]["text"].startswith("이 법은")
    assert body["annexes"][0]["title"] == "개인정보 처리 업무"


def test_deleted_article_detected():
    body = X.parse_law_body(LAW_BODY_XML)
    deleted = X.find_article(body["articles"], 30)
    assert deleted["deleted"] is True


def test_parse_article_lookup_single():
    out = X.parse_article_lookup(LAW_BODY_XML.split("<조문>")[0] + """
  <조문단위><조문번호>29</조문번호><조문제목>안전성 확보조치</조문제목>
  <조문내용>제29조(안전성 확보조치) ...</조문내용><조문변경여부>Y</조문변경여부>
  <항><항번호>1</항번호><항내용>① ...</항내용></항></조문단위></Law>""")
    assert out["error"] is None
    assert out["article"]["no"] == "제29조"
    assert out["article"]["hang"][0]["no"] == "1"


def test_parse_three_tier():
    out = X.parse_three_tier(THREE_TIER_XML)
    assert out["error"] is None
    row = out["rows"][0]
    assert row["article"] == "제29조"
    assert "제30조" in row["decree_text"]
    assert "제5조" in row["rule_text"]


def test_parse_old_new_pairs_only_changed():
    out = X.parse_old_new(OLD_NEW_XML)
    assert out["error"] is None
    nos = [p["no"] for p in out["pairs"]]
    assert "제1조" not in nos          # 동일 조문은 제외
    changed = next(p for p in out["pairs"] if p["no"] == "제2조")
    assert "종전" in changed["old"] and "새" in changed["new"]
    added = next(p for p in out["pairs"] if p["no"] == "제3조")
    assert added["old"] == ""


def test_parse_generic_list():
    out = X.parse_generic_list(GENERIC_LIST_XML, "lsAbrv")
    assert out["error"] is None
    assert len(out["items"]) == 2
    assert out["items"][0]["fields"]["법령약칭명"] == "개보법"


def test_plain_text_fallback():
    text = X.plain_text("<Law><a>값1</a><b><c>값2</c></b></Law>")
    assert "값1" in text and "값2" in text


@pytest.mark.parametrize("xml", ["", "<html></html>", "not xml"])
def test_parse_errors_are_graceful(xml):
    body = X.parse_law_body(xml)
    assert body["articles"] == []
    assert body["error"]
