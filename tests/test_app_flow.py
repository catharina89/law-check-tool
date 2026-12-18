# -*- coding: utf-8 -*-
"""
문서 검사 탭의 전체 흐름(추출 → 검사 → 결과 표 → 다운로드)을
가짜 API로 끝까지 실행해 보는 통합 테스트. 네트워크는 쓰지 않는다.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

streamlit = pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from conftest import ARTICLE_LOOKUP_XML, item, search_result  # noqa: E402
from lawcheck.api import LawApi, SearchResult  # noqa: E402
from lawcheck.xmlparse import parse_article_lookup  # noqa: E402

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")
IP = "개인정보 보호법"
EG = "전자정부법"


def _law_item(name, **kw):
    base = dict(law_id="011357", mst="283333", enforce_date="20240915", proclaim_date="20240315",
                dept="개인정보보호위원회", url="https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=283333")
    base.update(kw)
    return item(name, **base)


@pytest.fixture
def patched_api(monkeypatch):
    def fake_search_name(self, name, target="law", display=30, search_range=None, nw=None):
        if name in (IP, f"{IP} 시행령"):
            return search_result(name, [_law_item(name)], target="law")
        if name == EG:
            return search_result(name, [_law_item(name, law_id="010001", mst="270000")], target="law")
        return SearchResult(query=name, target=target, total_count=0, items=[], error="검색결과 없음")

    def fake_search_upcoming(self, name, lid=None):
        return SearchResult(query=name, target="eflaw", total_count=0, items=[], error="검색결과 없음")

    def fake_get_article(self, law_id, article, mst=None):
        out = parse_article_lookup(ARTICLE_LOOKUP_XML)
        out["basic"] = {"법령명_한글": IP}
        return out

    monkeypatch.setattr(LawApi, "search_name", fake_search_name)
    monkeypatch.setattr(LawApi, "search_upcoming", fake_search_upcoming)
    monkeypatch.setattr(LawApi, "get_article", fake_get_article)
    monkeypatch.setattr(LawApi, "list_deleted", lambda self, q: {"items": [], "error": "없음"})
    monkeypatch.setenv("LAW_API_OC", "TEST_OC")
    return monkeypatch


def test_document_check_flow_end_to_end(patched_api):
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception, [e.value for e in at.exception]

    paste = next(t for t in at.text_area if "붙여넣" in (t.label or ""))
    paste.set_value("1. 「개인정보 보호법」 제29조 제1항 제1호\n2. 「전자정부법」 제45조\n3. 「가상없는법」")
    at.run()
    assert not at.exception, [e.value for e in at.exception]

    run_btn = next(b for b in at.button if "전체 검사 시작" in (b.label or ""))
    run_btn.click().run()
    assert not at.exception, [e.value for e in at.exception]

    metrics = {m.label: m.value for m in at.metric}
    assert metrics.get("검사 건수") == "3건"
    assert metrics.get("조문 검증") == "2건"
    assert metrics.get("⚠️ 조치 필요") == "1건"

    # 명칭 결과표에 일치·불일치가 함께 들어간다
    name_df = next(df.value for df in at.dataframe
                   if "입력 명칭" in list(df.value.columns))
    statuses = dict(zip(name_df["입력 명칭"], name_df["검사 결과"]))
    assert statuses[IP].startswith("✅")
    assert statuses["가상없는법"].startswith("⚠️")

    # 다운로드 버튼(엑셀·CSV·Markdown·HTML·JSON)
    labels = [b.label for b in at.get("download_button")]
    assert any("엑셀" in lab for lab in labels)
    assert any("CSV" in lab for lab in labels)
    assert any("Markdown" in lab for lab in labels)
    assert any("HTML" in lab for lab in labels)


def test_sample_document_button(monkeypatch):
    monkeypatch.setenv("LAW_API_OC", "TEST_OC")
    at = AutodocRun()
    at.run()
    btn = next(b for b in at.button if "샘플 문서 불러오기" in (b.label or ""))
    btn.click().run()
    assert not at.exception, [e.value for e in at.exception]
    metrics = {m.label: m.value for m in at.metric}
    assert metrics.get("찾은 법령·지침") == "11건"
    assert metrics.get("찾은 조문 인용") == "12건"


def test_results_render_charts_cards_and_drilldown(patched_api):
    """검사 후 요약 카드·KPI·차트·드릴다운이 모두 그려지고 오류가 없다."""
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    paste = next(t for t in at.text_area if "붙여넣" in (t.label or ""))
    paste.set_value("1. 「개인정보 보호법」 제29조 제1항 제1호\n2. 「전자정부법」 제45조\n3. 「가상없는법」")
    at.run()
    next(b for b in at.button if "전체 검사 시작" in (b.label or "")).click().run()
    assert not at.exception, [e.value for e in at.exception]

    # 차트(도넛·언급 순위·조문 상태·인용 순위)가 그려진다
    assert len(at.get("plotly_chart")) >= 3

    body = " ".join(str(m.value) for m in at.markdown)
    assert "lc-kpi-grid" in body
    assert "lc-pills" in body
    assert "lc-section" in body

    # 대시보드 드릴다운: 조치 필요 항목 선택 위젯
    assert any("항목 선택" in (s.label or "") for s in at.selectbox)
    assert any("빠른 검색" in (t.label or "") for t in at.text_input)


def AutodocRun():
    return AppTest.from_file(APP, default_timeout=180)
