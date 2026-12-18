# -*- coding: utf-8 -*-
"""Streamlit 앱 자체가 오류 없이 렌더링되는지 확인한다(AppTest, 네트워크 호출 없음)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

streamlit = pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")


def test_app_renders_without_api_key(monkeypatch):
    monkeypatch.delenv("LAW_API_OC", raising=False)
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    labels = [t.label for t in at.tabs]
    assert any("문서 검사" in lab for lab in labels)
    assert any("법령 조회" in lab for lab in labels)
    assert any("도움말" in lab for lab in labels)
    # 인증값이 없으면 안내 문구가 보인다
    assert any("API 인증값" in str(info.value) for info in at.info)


def test_app_renders_with_dummy_key(monkeypatch):
    monkeypatch.setenv("LAW_API_OC", "DUMMY_OC_FOR_TEST")
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("설정되어 있습니다" in str(s.value) for s in at.success)


def test_document_tab_paste_flow_without_api(monkeypatch):
    """붙여넣은 본문에서 법령명·조문을 추출하는 흐름(네트워크 없이)."""
    monkeypatch.delenv("LAW_API_OC", raising=False)
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    text_areas = at.text_area
    target = next((t for t in text_areas if "붙여넣" in (t.label or "")), None)
    assert target is not None
    target.set_value("1. 「개인정보 보호법」 제29조 제1항 제2호\n2. 「전자정부법」")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    metrics = {m.label: m.value for m in at.metric}
    assert metrics.get("찾은 법령·지침") == "2건"
    assert metrics.get("찾은 조문 인용") == "1건"


def test_help_tab_lists_open_sources(monkeypatch):
    monkeypatch.delenv("LAW_API_OC", raising=False)
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    body = "\n".join(str(m.value) for m in at.markdown)
    assert "korean-law-mcp" in body
    assert "law.go.kr" in body
    # UI·시각화 참고 오픈소스도 도움말에 남긴다
    assert "streamlit-extras" in body
    assert "diff2html" in body


def test_dashboard_tab_has_empty_state_without_result(monkeypatch):
    monkeypatch.delenv("LAW_API_OC", raising=False)
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("대시보드" in (t.label or "") for t in at.tabs)
    body = "\n".join(str(m.value) for m in at.markdown)
    assert "lc-empty" in body
    assert "아직 검사 결과가 없습니다" in body
    # 결과가 없어도 차트 자리에 빈 상태 카드를 보여 준다
    assert at.get("plotly_chart") == []
