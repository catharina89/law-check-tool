# -*- coding: utf-8 -*-
"""UI 문자열 모듈(lawcheck/ui.py) 단위 테스트 — 이스케이프·구성 요소·Diff를 검사한다."""
from lawcheck import ui as U


# ------------------------------------------------------------------
# 이스케이프
# ------------------------------------------------------------------
def test_esc_escapes_markup_and_handles_none():
    assert U.esc("<b>x</b>") == "&lt;b&gt;x&lt;/b&gt;"
    assert U.esc(None) == ""
    assert U.esc(3) == "3"


def test_no_raw_script_through_any_helper():
    payload = "<script>alert(1)</script>"
    pieces = [
        U.pill(payload, "ok", 1),
        U.kpi_cards([{"label": payload, "value": payload, "hint": payload}]),
        U.section(payload, payload),
        U.empty_state(payload, payload),
        U.diff_cards([{"조문": payload, "구분": "변경", "이전": payload, "현행": payload}]),
        U.bar_list([{"label": payload, "count": 1}]),
    ]
    for html in pieces:
        assert "<script>" not in html
        assert "&lt;script&gt;" in html


# ------------------------------------------------------------------
# 스타일시트
# ------------------------------------------------------------------
def test_css_contains_key_design_tokens():
    for token in ["lc-kpi", "lc-pill", "lc-empty", "lc-diff", "lc-bar-row",
                  "stMetric", "lc-section", "lc-del", "lc-ins"]:
        assert token in U.CSS
    assert U.CSS.strip().startswith("<style>")
    assert U.CSS.strip().endswith("</style>")


def test_pill_rules_cover_every_status_bucket():
    from lawcheck.config import STATUS_STYLE
    for bucket in STATUS_STYLE:
        assert f".lc-pill.lc-{bucket}" in U.CSS


def test_report_css_is_self_contained():
    for token in ["lc-kpi-grid", "lc-bar-row", "lc-diff-card", "lc-section"]:
        assert token in U.REPORT_CSS
    assert "<style>" not in U.REPORT_CSS


# ------------------------------------------------------------------
# 배지·카드
# ------------------------------------------------------------------
def test_pill_uses_bucket_class_and_count():
    html = U.pill("✅ 명칭 일치", "ok", 3)
    assert "lc-pill lc-ok" in html
    assert "✅ 명칭 일치" in html
    assert ">3</span>" in html


def test_pill_unknown_bucket_falls_back():
    assert "lc-muted" in U.pill("기타", "없는버킷")
    assert "lc-muted" in U.pill("기타")


def test_status_pills_rows_and_empty():
    html = U.status_pills([
        {"label": "✅ 명칭 일치", "bucket": "ok", "count": 2},
        {"label": "⚠️ 검색결과 없음", "bucket": "notfound", "count": 1},
    ])
    assert html.startswith("<div class='lc-pills'>")
    assert html.count("lc-pill ") == 2
    assert U.status_pills([]) == ""
    assert "없습니다" in U.status_pills([], empty="집계 없습니다")


def test_kpi_cards_tones_and_hint():
    html = U.kpi_cards([
        {"label": "검사 건수", "value": "3건", "tone": "navy"},
        {"label": "조치 필요", "value": "1건", "hint": "불일치", "tone": "bad"},
    ])
    assert html.count("<div class='lc-kpi'") == 2
    assert U.TONE_COLORS["bad"] in html
    assert "불일치" in html
    assert U.kpi_cards([]) == ""


def test_kpi_cards_unknown_tone_falls_back_to_navy():
    html = U.kpi_cards([{"label": "x", "value": "1", "tone": "???"}])
    assert U.TONE_COLORS["navy"] in html


def test_section_and_empty_state():
    html = U.section("요약", "문서 기준")
    assert "lc-section-title" in html and "문서 기준" in html
    assert "lc-section-cap" not in U.section("요약")
    card = U.empty_state("자료 없음", "샘플을 실행하세요", "📈")
    assert "lc-empty-icon" in card and "📈" in card and "샘플을 실행하세요" in card
    assert "lc-empty-body" not in U.empty_state("자료 없음")


def test_legend_default_and_custom():
    default = U.legend()
    assert "lc-legend" in default and "명칭 일치" in default
    custom = U.legend([{"label": "30일 이내", "color": "#B91C1C"}])
    assert "#B91C1C" in custom
    assert U.legend([]) == ""


def test_bar_list_normalises_widths():
    html = U.bar_list([{"label": "가", "count": 10, "color": "#111111"},
                       {"label": "나", "count": 5}])
    assert "width:100.0%" in html
    assert "width:50.0%" in html
    assert html.count("lc-bar-row") == 2
    assert U.bar_list([]) == ""


def test_bar_list_handles_zero_counts():
    html = U.bar_list([{"label": "가", "count": 0}])
    assert "width:2.0%" in html      # 0이어도 최소 폭은 남긴다


def test_note_wraps_and_escapes():
    assert "lc-note" in U.note("안내")
    assert "<b>" not in U.note("<b>")


# ------------------------------------------------------------------
# Diff
# ------------------------------------------------------------------
def test_word_diff_marks_insert_and_delete():
    old_html, new_html = U.word_diff("제29조 제1항 제2호", "제29조 제1항 제3호")
    assert "lc-del" in old_html and "제2호" in old_html
    assert "lc-ins" in new_html and "제3호" in new_html
    assert "lc-eq" in old_html


def test_word_diff_identical_text_has_no_marks():
    old_html, new_html = U.word_diff("같은 문구", "같은 문구")
    assert "lc-ins" not in new_html and "lc-del" not in old_html
    assert "같은 문구" in old_html


def test_word_diff_empty_inputs():
    assert U.word_diff("", "") == ("", "")
    old_html, new_html = U.word_diff("", "새 조문")
    assert old_html == ""
    assert "lc-ins" in new_html


def test_diff_html_shows_both_columns_and_none_cell():
    html = U.diff_html("종전 정의", "")
    assert "lc-diff" in html and "이전(구)" in html and "현행(신)" in html
    assert "(없음)" in html


def test_diff_cards_kind_classes_and_empty():
    html = U.diff_cards([
        {"조문": "제2조", "구분": "변경", "이전": "종전 정의", "현행": "새 정의"},
        {"조문": "제3조", "구분": "신설", "현행": "제3조(신설)"},
        {"조문": "제4조", "구분": "삭제", "이전": "제4조(삭제)"},
    ])
    assert html.count("lc-diff-card") == 3
    assert "신설" in html and "삭제" in html and "변경" in html
    assert "lc-ins" in html and "lc-del" in html
    empty = U.diff_cards([])
    assert "lc-empty" in empty and "신구 비교" in empty


def test_diff_cards_limit_and_overflow_note():
    changes = [{"조문": f"제{i}조", "구분": "변경", "이전": "가", "현행": "나"} for i in range(5)]
    html = U.diff_cards(changes, limit=2)
    assert html.count("lc-diff-card") == 2
    assert "외 3건" in html


def test_diff_cards_skips_non_dict_rows():
    assert "lc-diff-card" in U.diff_cards([None, "x", {"조문": "제1조", "구분": "신설", "현행": "새"}])
