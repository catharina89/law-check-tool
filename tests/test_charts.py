# -*- coding: utf-8 -*-
"""시각화 모듈(lawcheck/charts.py) 단위 테스트 — 그림 객체와 데이터 집계를 검사한다."""
from datetime import timedelta

import pytest

from lawcheck import charts as C
from lawcheck.utils import today_kst
from lawcheck.verify import ArticleCheck, NameCheck


def names():
    return [
        NameCheck(input_name="개인정보 보호법", status="ok", label="✅ 명칭 일치",
                  official_name="개인정보 보호법", mentions=5,
                  url="https://www.law.go.kr/x"),
        NameCheck(input_name="정보통신망법", status="alias", label="🟣 약칭 사용", mentions=2),
        NameCheck(input_name="국가정보화 기본법", status="renamed", label="🟠 제명 변경", mentions=0),
        NameCheck(input_name="가상없는법", status="notfound", label="⚠️ 검색결과 없음"),
        NameCheck(input_name="이상한법", status="weird", label="❔ 알 수 없음"),
    ]


def articles():
    return [
        ArticleCheck(law_input="개인정보 보호법", article_input="제29조", status="ok",
                     label="✅ 조문 확인"),
        ArticleCheck(law_input="개인정보 보호법", article_input="제99조", status="deleted",
                     label="⛔ 삭제된 조문"),
        ArticleCheck(law_input="전자정부법", article_input="제45조", status="mismatch",
                     label="⚠️ 항 불일치"),
    ]


def citations():
    return [
        {"law": "개인정보 보호법", "label": "제29조"},
        {"law": "개인정보 보호법", "label": "제29조 제1항"},
        {"law": "전자정부법", "label": "제45조"},
        {"law": "", "label": "제1조"},
        "잘못된 값",
    ]


# ------------------------------------------------------------------
# 상태 집계
# ------------------------------------------------------------------
def test_status_rows_groups_and_orders():
    rows = C.status_rows(names())
    counts = {r["bucket"]: r["count"] for r in rows}
    assert counts["ok"] == 1
    assert counts["alias"] == 1
    assert counts["notfound"] == 1
    # 정의되지 않은 상태 코드도 빠뜨리지 않는다
    assert counts["weird"] == 1
    order = [r["bucket"] for r in rows]
    assert order.index("ok") < order.index("notfound")
    assert all(r["label"] for r in rows)


def test_status_rows_color_comes_from_config():
    row = next(r for r in C.status_rows(names()) if r["bucket"] == "ok")
    assert row["color"].startswith("#")


def test_status_rows_empty():
    assert C.status_rows([]) == []
    assert C.status_rows(None) == []


def test_article_rows_counts_and_labels():
    rows = C.article_rows(articles())
    counts = {r["bucket"]: r["count"] for r in rows}
    assert counts == {"ok": 1, "deleted": 1, "mismatch": 1}
    assert all(r["label"] for r in rows)


def test_bucket_of_accepts_dict_rows():
    assert C.status_rows([{"상태": "ok"}])[0]["bucket"] == "ok"
    assert C.status_rows([None])[0]["bucket"] == "error"


# ------------------------------------------------------------------
# 분포 차트
# ------------------------------------------------------------------
def test_donut_status_builds_pie_with_total():
    fig = C.donut_status(names())
    assert fig is not None
    trace = fig.data[0]
    assert trace.hole and trace.hole >= 0.4
    assert sum(trace.values) == len(names())
    ann = fig.layout.annotations[0].text
    assert f"{len(names())}" in ann


def test_donut_status_empty_returns_none():
    assert C.donut_status([]) is None


def test_bar_status_is_horizontal_and_sorted():
    fig = C.bar_status(names())
    assert fig is not None
    trace = fig.data[0]
    assert trace.orientation == "h"
    assert sum(trace.x) == len(names())
    assert list(trace.x) == sorted(trace.x)


def test_bar_status_empty_returns_none():
    assert C.bar_status([]) is None


def test_bar_articles_empty_and_filled():
    assert C.bar_articles([]) is None
    fig = C.bar_articles(articles())
    assert fig is not None
    assert fig.data[0].orientation == "h"


# ------------------------------------------------------------------
# 인용·언급
# ------------------------------------------------------------------
def test_bar_mentions_sorted_desc_and_limited():
    fig = C.bar_mentions(names(), top=1)
    assert fig is not None
    assert len(fig.data[0].y) == 1
    assert fig.data[0].x[0] == 5          # 가장 많이 언급된 법령
    assert "개인정보" in fig.data[0].y[0]


def test_bar_mentions_returns_none_without_counts():
    only_zero = [NameCheck(input_name="가상없는법", status="notfound", mentions=0)]
    assert C.bar_mentions(only_zero) is None
    assert C.bar_mentions([]) is None


def test_law_counts_ignores_bad_rows():
    counts = C.law_counts(citations())
    assert counts == [("개인정보 보호법", 2), ("전자정부법", 1)]
    assert C.law_counts([]) == []


def test_bar_citations_empty_returns_none():
    assert C.bar_citations([]) is None
    fig = C.bar_citations(citations(), top=1)
    assert fig is not None
    assert fig.data[0].x[0] == 2


def test_treemap_citations_hierarchy():
    fig = C.treemap_citations(citations())
    assert fig is not None
    trace = fig.data[0]
    ids = list(trace.ids)
    assert ids[0] == "root"
    assert "law::개인정보 보호법" in ids
    assert any(i.startswith("art::개인정보 보호법::") for i in ids)
    # root 값 = 전체 인용 수
    assert trace.values[0] == 3
    # 부모 관계가 맞물린다
    for node_id, parent in zip(trace.ids, trace.parents):
        if parent:
            assert parent in ids


def test_treemap_citations_empty_and_fallback_label():
    assert C.treemap_citations([]) is None
    fig = C.treemap_citations([{"law": "전자정부법"}])
    assert fig is not None
    assert any("조문 미상" in str(x) for x in fig.data[0].labels)


# ------------------------------------------------------------------
# 시행 예정 타임라인
# ------------------------------------------------------------------
def test_urgency_boundaries():
    assert C.urgency_of(0)[0] == "30일 이내"
    assert C.urgency_of(30)[0] == "30일 이내"
    assert C.urgency_of(31)[0] == "90일 이내"
    assert C.urgency_of(91)[0] == "180일 이내"
    assert C.urgency_of(181)[0] == "180일 이후"
    assert C.urgency_of(-1)[0] == "시행 지남"
    assert C.urgency_of(None)[0] == "시행일 미상"


def test_timeline_upcoming_marks_dday_and_today_line():
    today = today_kst()
    soon = (today + timedelta(days=10)).strftime("%Y%m%d")
    later = (today + timedelta(days=200)).strftime("%Y%m%d")
    items = [
        {"name": "개인정보 보호법", "enforce_date": soon, "change_type": "일부개정"},
        {"name": "전자정부법", "enforce_ymd": later, "change_type": "전부개정"},
        {"name": "깨진법", "enforce_date": "언젠가"},
        "잘못된 값",
    ]
    fig = C.timeline_upcoming(items, today=today)
    assert fig is not None
    trace = fig.data[0]
    assert len(trace.x) == 2                     # 해석 불가 값은 빠진다
    assert "D-10" in list(trace.text)
    assert "D-200" in list(trace.text)
    colors = list(trace.marker.color)
    assert colors[0] == "#B91C1C"                # 30일 이내
    assert colors[1] == "#1F3864"                # 180일 이후
    assert fig.layout.shapes, "오늘 기준선이 있어야 한다"


def test_timeline_upcoming_empty_returns_none():
    assert C.timeline_upcoming([]) is None
    assert C.timeline_upcoming([{"name": "x"}]) is None


def test_timeline_upcoming_uses_default_name_and_limit():
    today = today_kst()
    day = (today + timedelta(days=5)).strftime("%Y%m%d")
    fig = C.timeline_upcoming([{"enforce_date": day}], default_name="개인정보 보호법", today=today)
    assert fig is not None
    assert list(fig.data[0].y) == ["개인정보 보호법"]
    many = [{"name": f"법{i}", "enforce_date": day} for i in range(10)]
    fig2 = C.timeline_upcoming(many, today=today, max_items=4)
    assert len(fig2.data[0].x) == 4


def test_soon_count_and_legend_rows():
    today = today_kst()
    items = [
        {"name": "a", "enforce_date": (today + timedelta(days=3)).strftime("%Y%m%d")},
        {"name": "b", "enforce_date": (today + timedelta(days=120)).strftime("%Y%m%d")},
        {"name": "c", "enforce_date": (today - timedelta(days=3)).strftime("%Y%m%d")},
    ]
    assert C.soon_count(items, today=today) == 1
    rows = C.timeline_legend_rows(items, today=today)
    counts = {r["label"]: r["count"] for r in rows}
    assert counts["30일 이내"] == 1
    assert counts["180일 이내"] == 1
    assert all(r["color"] for r in rows)


# ------------------------------------------------------------------
# 네트워크
# ------------------------------------------------------------------
def test_network_figure_draws_edges_and_nodes():
    nodes = [{"id": "a", "label": "A", "x": 0, "y": 0},
             {"id": "b", "label": "B", "x": 1, "y": 1}]
    edges = [{"source": "a", "target": "b"}]
    fig = C.network_figure(nodes, edges)
    assert fig is not None
    assert len(fig.data) == 2                    # 선 + 점
    assert list(fig.data[1].text) == ["A", "B"]


def test_network_figure_skips_unknown_edges_and_blocks_axes():
    nodes = [{"id": "a", "label": "A", "x": 0, "y": 0}]
    fig = C.network_figure(nodes, [{"source": "a", "target": "없음"}])
    assert fig is not None
    assert len(fig.data) == 1                    # 노드만
    assert fig.layout.xaxis.visible is False


def test_network_figure_empty():
    assert C.network_figure([], []) is None


def test_system_graph_three_tiers():
    system = {"nodes": [
        {"role": "법률", "name": "개인정보 보호법", "status": "확인", "enforce_date": "20240915"},
        {"role": "시행령", "name": "개인정보 보호법 시행령", "status": "확인"},
        {"role": "시행규칙", "name": "개인정보 보호법 시행규칙", "status": "검색 안 됨"},
    ], "delegation": [{"article": "제29조"}]}
    fig = C.system_graph(system)
    assert fig is not None
    node_trace = fig.data[-1]
    assert len(node_trace.x) == 3
    colors = list(node_trace.marker.color)
    assert colors[0] == C.NODE_OK
    assert colors[2] == C.NODE_MISSING
    # 하위법령을 찾지 못한 연결은 점선
    line_styles = [t.line.dash for t in fig.data[:-1]]
    assert "dot" in line_styles
    assert any("위임조문" in (a.text or "") for a in fig.layout.annotations)


def test_system_graph_empty():
    assert C.system_graph(None) is None
    assert C.system_graph({"nodes": []}) is None
    assert C.system_graph({"nodes": [{"role": "법률"}]}) is None


def test_citation_network_limits_laws():
    many = [{"law": f"법{i}", "label": "제1조"} for i in range(10)]
    fig = C.citation_network(many, max_laws=3, max_articles=1)
    assert fig is not None
    node_trace = fig.data[-1]
    labels = list(node_trace.text)
    assert "문서" in labels
    law_nodes = [lab for lab in labels if lab.startswith("법") and "문서" not in lab]
    assert len(law_nodes) == 3


def test_citation_network_empty():
    assert C.citation_network([]) is None
    assert C.citation_network([{"law": ""}]) is None


def test_plotly_config_hides_logo():
    assert C.PLOTLY_CONFIG["displaylogo"] is False


@pytest.mark.parametrize("fn,arg", [
    (C.donut_status, []), (C.bar_status, []), (C.bar_articles, []),
    (C.bar_mentions, []), (C.bar_citations, []), (C.treemap_citations, []),
    (C.timeline_upcoming, []), (C.citation_network, []),
])
def test_all_charts_are_defensive(fn, arg):
    assert fn(arg) is None


def test_urgency_far_color_is_navy():
    assert C.urgency_of(365)[1] == C.URGENCY_FAR
