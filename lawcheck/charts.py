# -*- coding: utf-8 -*-
"""
lawcheck.charts — 인터랙티브 시각화(Plotly)
==========================================
검사 결과를 도넛·수평 막대·트리맵·타임라인·네트워크 그래프로 그린다.

- Streamlit에 의존하지 않는다. 그림 객체(plotly Figure)만 만들어 돌려주므로
  단위 테스트에서 데이터·색·트레이스를 그대로 검사할 수 있다.
- 데이터가 비었거나 해석할 수 없으면 `None`을 돌려준다. 화면은 이때 빈 상태 카드로 대체한다.
- 네트워크 그래프는 외부 그래프 라이브러리(graphviz·pyvis·networkx) 없이
  좌표를 직접 계산해 Plotly 선·점으로 그린다(의존성 충돌 없이 어디서나 동작).
"""
from __future__ import annotations

import math
from collections import Counter
from datetime import date, timedelta

import plotly.graph_objects as go

from .config import ARTICLE_STATUS_TEXT, STATUS_EMOJI, STATUS_STYLE, STATUS_TEXT
from .utils import parse_ymd, today_kst, truncate

# ------------------------------------------------------------------
# 테마
# ------------------------------------------------------------------
FONT_FAMILY = (
    "-apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', 'Malgun Gothic', "
    "'Noto Sans KR', 'Segoe UI', sans-serif"
)
NAVY = "#1F3864"
NAVY_LIGHT = "#3B5A94"
INK = "#1F2937"
MUTED = "#6B7280"
GRID = "#E5E7EB"
EDGE = "#CBD5E1"

# 상태 표시 순서(정상 → 조치 필요)
STATUS_ORDER = (
    "ok", "corrected", "alias", "renamed", "upcoming",
    "mismatch", "abolished", "notfound", "error",
)
ARTICLE_ORDER = ("ok", "changed", "deleted", "nohit", "error")
ARTICLE_LABEL = dict(ARTICLE_STATUS_TEXT)
ARTICLE_COLOR = {
    "ok": "#A7F3D0", "changed": "#FED7AA", "deleted": "#FECACA",
    "nohit": "#FDE68A", "error": "#E5E7EB",
}

# 시행예정 임박도 색
URGENCY_STEPS = (
    (30, "#B91C1C", "30일 이내"),
    (90, "#EA580C", "90일 이내"),
    (180, "#CA8A04", "180일 이내"),
)
URGENCY_FAR = "#1F3864"

# 화면용 Plotly 설정(로고 숨김·불필요한 도구 제거)
PLOTLY_CONFIG = {
    "displaylogo": False,
    "responsive": True,
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"],
}

# 네트워크 노드 색
NODE_OK = "#A7F3D0"
NODE_MISSING = "#FDE68A"
NODE_ERROR = "#FECACA"
NODE_UNKNOWN = "#E2E8F0"


# ------------------------------------------------------------------
# 공용 도우미
# ------------------------------------------------------------------
def _status_color(bucket: str) -> str:
    style = STATUS_STYLE.get(bucket) or STATUS_STYLE["notfound"]
    return style[0]


def _bucket_of(obj) -> str:
    """NameCheck/ArticleCheck/행 딕셔너리에서 상태 버킷을 꺼낸다."""
    if obj is None:
        return "error"
    if isinstance(obj, dict):
        return str(obj.get("상태") or obj.get("status") or "error")
    return str(getattr(obj, "status", "") or "error")


def _as_date(value) -> date | None:
    if isinstance(value, date):
        return value
    return parse_ymd(value)


def _base_layout(fig: go.Figure, title: str = "", height: int = 340,
                 show_legend: bool = False) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0.01, xanchor="left", font=dict(size=15, color=INK)),
        height=height,
        margin=dict(l=8, r=8, t=44 if title else 16, b=8),
        font=dict(family=FONT_FAMILY, size=12, color=INK),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        showlegend=show_legend,
        legend=dict(orientation="h", yanchor="bottom", y=-0.2, x=0, font=dict(size=11)),
        hoverlabel=dict(font=dict(family=FONT_FAMILY, size=12)),
        bargap=0.28,
    )
    return fig


# ------------------------------------------------------------------
# 상태 분포
# ------------------------------------------------------------------
def status_rows(checks) -> list[dict]:
    """검증 결과를 상태 버킷별 [{bucket, label, count, color}]로 집계한다."""
    counts = Counter(_bucket_of(c) for c in checks or [])
    rows = []
    for bucket in STATUS_ORDER:
        n = counts.get(bucket, 0)
        if not n:
            continue
        rows.append({
            "bucket": bucket,
            "label": f"{STATUS_EMOJI.get(bucket, '•')} {STATUS_TEXT.get(bucket, bucket)}",
            "count": n,
            "color": _status_color(bucket),
        })
    # 정의되지 않은 상태 코드도 빠뜨리지 않는다
    for bucket, n in counts.items():
        if bucket not in STATUS_ORDER:
            rows.append({
                "bucket": bucket,
                "label": f"• {STATUS_TEXT.get(bucket, bucket)}",
                "count": n,
                "color": _status_color(bucket),
            })
    return rows


def article_rows(articles) -> list[dict]:
    """조문 검증 결과를 상태별 [{bucket, label, count, color}]로 집계한다."""
    counts = Counter(_bucket_of(a) for a in articles or [])
    rows = []
    for bucket in ARTICLE_ORDER:
        n = counts.get(bucket, 0)
        if not n:
            continue
        rows.append({
            "bucket": bucket,
            "label": ARTICLE_LABEL.get(bucket, bucket),
            "count": n,
            "color": ARTICLE_COLOR.get(bucket, "#E5E7EB"),
        })
    for bucket, n in counts.items():
        if bucket not in ARTICLE_ORDER:
            rows.append({"bucket": bucket, "label": f"• {bucket}", "count": n,
                         "color": "#E5E7EB"})
    return rows


def donut_status(checks, title: str = "검증 상태 분포", height: int = 320) -> go.Figure | None:
    """법령·지침 검증 상태 도넛 차트. 데이터가 없으면 None."""
    rows = status_rows(checks)
    if not rows:
        return None
    labels = [r["label"] for r in rows]
    values = [r["count"] for r in rows]
    colors = [r["color"] for r in rows]
    fig = go.Figure(
        go.Pie(
            labels=labels, values=values, hole=0.58, sort=False,
            marker=dict(colors=colors, line=dict(color="#FFFFFF", width=2)),
            textinfo="value", textposition="inside", insidetextorientation="horizontal",
            textfont=dict(size=12, color=INK),
            hovertemplate="%{label}<br>%{value}건 (%{percent})<extra></extra>",
        )
    )
    total = sum(values)
    fig.add_annotation(text=f"<b>{total}</b>건", x=0.5, y=0.5, showarrow=False,
                       font=dict(size=20, color=NAVY))
    _base_layout(fig, title, height, show_legend=True)
    fig.update_layout(margin=dict(l=8, r=8, t=44 if title else 16, b=8))
    return fig


def bar_status(checks, title: str = "검증 상태별 건수", height: int = 300) -> go.Figure | None:
    """상태별 수평 막대. 도넛보다 정확한 비교가 필요할 때 쓴다."""
    rows = status_rows(checks)
    if not rows:
        return None
    rows = sorted(rows, key=lambda r: r["count"])
    fig = go.Figure(
        go.Bar(
            x=[r["count"] for r in rows], y=[r["label"] for r in rows],
            orientation="h",
            marker=dict(color=[r["color"] for r in rows],
                        line=dict(color=NAVY_LIGHT, width=1)),
            text=[f"{r['count']}건" for r in rows], textposition="outside",
            textfont=dict(size=12, color=INK),
            hovertemplate="%{y}: %{x}건<extra></extra>",
        )
    )
    _base_layout(fig, title, height)
    fig.update_xaxes(showgrid=True, gridcolor=GRID, zeroline=False,
                     title_text="건수", rangemode="tozero")
    fig.update_yaxes(showgrid=False, title_text="")
    x_max = max(r["count"] for r in rows)
    fig.update_xaxes(range=[0, x_max * 1.18])
    return fig


def bar_articles(articles, title: str = "조문 검증 상태", height: int = 300) -> go.Figure | None:
    """조문 검증 상태 분포 막대."""
    rows = article_rows(articles)
    if not rows:
        return None
    rows = sorted(rows, key=lambda r: r["count"])
    fig = go.Figure(
        go.Bar(
            x=[r["count"] for r in rows], y=[r["label"] for r in rows], orientation="h",
            marker=dict(color=[r["color"] for r in rows],
                        line=dict(color=NAVY_LIGHT, width=1)),
            text=[f"{r['count']}건" for r in rows], textposition="outside",
            textfont=dict(size=12, color=INK),
            hovertemplate="%{y}: %{x}건<extra></extra>",
        )
    )
    _base_layout(fig, title, height)
    fig.update_xaxes(showgrid=True, gridcolor=GRID, zeroline=False, title_text="건수",
                     range=[0, max(r["count"] for r in rows) * 1.18])
    fig.update_yaxes(showgrid=False)
    return fig


# ------------------------------------------------------------------
# 문서 내 인용·언급
# ------------------------------------------------------------------
def bar_mentions(checks, top: int = 10, title: str = "문서 내 언급이 많은 법령",
                 height: int | None = None) -> go.Figure | None:
    """문서 안에서 이름이 자주 나온 법령 TOP N. 언급 정보가 없으면 None."""
    rows = []
    for c in checks or []:
        n = int(getattr(c, "mentions", 0) or 0)
        if n <= 0:
            continue
        name = getattr(c, "input_name", "") or getattr(c, "official_name", "") or "(명칭 없음)"
        rows.append({
            "name": name, "count": n,
            "status": _bucket_of(c),
            "label": getattr(c, "label", "") or "",
            "url": getattr(c, "url", "") or "",
        })
    if not rows:
        return None
    rows.sort(key=lambda r: (-r["count"], r["name"]))
    rows = rows[: max(1, top)]
    rows.reverse()
    height = height or max(240, 34 * len(rows) + 90)
    fig = go.Figure(
        go.Bar(
            x=[r["count"] for r in rows], y=[truncate(r["name"], 24) for r in rows],
            orientation="h",
            marker=dict(color=[_status_color(r["status"]) for r in rows],
                        line=dict(color=NAVY_LIGHT, width=1)),
            text=[f"{r['count']}회" for r in rows], textposition="outside",
            textfont=dict(size=12, color=INK),
            customdata=[[r["name"], r["label"], r["url"]] for r in rows],
            hovertemplate="<b>%{customdata[0]}</b><br>언급 %{x}회<br>%{customdata[1]}"
                          "<extra></extra>",
        )
    )
    _base_layout(fig, title, height)
    fig.update_xaxes(showgrid=True, gridcolor=GRID, zeroline=False, title_text="언급 횟수",
                     range=[0, max(r["count"] for r in rows) * 1.25])
    fig.update_yaxes(showgrid=False)
    return fig


def law_counts(citations) -> list[tuple[str, int]]:
    """인용 목록에서 법령명별 인용 건수를 센다(많은 순)."""
    counter: Counter[str] = Counter()
    for c in citations or []:
        if not isinstance(c, dict):
            continue
        law = str(c.get("law") or "").strip()
        if not law:
            continue
        counter[law] += 1
    return counter.most_common()


def bar_citations(citations, top: int = 12, title: str = "법령별 인용 조문 수",
                  height: int | None = None) -> go.Figure | None:
    """문서가 가장 많이 인용한 법령 TOP N."""
    pairs = law_counts(citations)[: max(1, top)]
    if not pairs:
        return None
    pairs = list(reversed(pairs))
    height = height or max(240, 34 * len(pairs) + 90)
    fig = go.Figure(
        go.Bar(
            x=[n for _, n in pairs], y=[truncate(law, 24) for law, _ in pairs],
            orientation="h",
            marker=dict(color=NAVY_LIGHT, line=dict(color=NAVY, width=1)),
            text=[f"{n}건" for _, n in pairs], textposition="outside",
            textfont=dict(size=12, color=INK),
            customdata=[[law] for law, _ in pairs],
            hovertemplate="<b>%{customdata[0]}</b><br>인용 %{x}건<extra></extra>",
        )
    )
    _base_layout(fig, title, height)
    fig.update_xaxes(showgrid=True, gridcolor=GRID, zeroline=False, title_text="인용 건수",
                     range=[0, max(n for _, n in pairs) * 1.25])
    fig.update_yaxes(showgrid=False)
    return fig


def treemap_citations(citations, title: str = "법령 → 조문 인용 지도",
                      height: int = 380) -> go.Figure | None:
    """문서 → 법령 → 조문 계층 트리맵. 어떤 법령의 어떤 조문을 많이 인용했는지 한눈에 본다."""
    by_law: dict[str, list[str]] = {}
    for c in citations or []:
        if not isinstance(c, dict):
            continue
        law = str(c.get("law") or "").strip()
        if not law:
            continue
        label = str(c.get("label") or c.get("article") or "").strip() or "조문 미상"
        by_law.setdefault(law, []).append(label)
    if not by_law:
        return None
    ids, labels, parents, values, colors, texts = ["root"], ["문서 인용"], [""], [0], ["#F1F5F9"], [""]
    palette = ["#1F3864", "#2F5597", "#3B6FB6", "#5B8AC9", "#7BA6DB", "#9BBFE8", "#B8D3F0"]
    total = 0
    for i, law in enumerate(sorted(by_law, key=lambda k: (-len(by_law[k]), k))):
        arts = by_law[law]
        colors_law = palette[i % len(palette)]
        ids.append(f"law::{law}")
        labels.append(truncate(law, 26))
        parents.append("root")
        values.append(len(arts))
        colors.append(colors_law)
        texts.append(f"{len(arts)}건")
        total += len(arts)
        art_counter = Counter(arts)
        for art, n in art_counter.most_common():
            ids.append(f"art::{law}::{art}")
            labels.append(truncate(art, 22))
            parents.append(f"law::{law}")
            values.append(n)
            colors.append(colors_law)
            texts.append(f"{n}건")
    values[0] = total
    fig = go.Figure(
        go.Treemap(
            ids=ids, labels=labels, parents=parents, values=values,
            branchvalues="total", text=texts, textinfo="label+text",
            marker=dict(colors=colors, line=dict(color="#FFFFFF", width=2)),
            textfont=dict(size=12, color="#FFFFFF"),
            hovertemplate="%{label}<br>%{text}<extra></extra>",
            tiling=dict(pad=2),
        )
    )
    _base_layout(fig, title, height)
    fig.update_traces(textfont=dict(size=12))
    return fig


# ------------------------------------------------------------------
# 시행 예정 타임라인
# ------------------------------------------------------------------
def urgency_of(days: int | None) -> tuple[str, str]:
    """남은 일수 → (임박도 이름, 색). 미래가 아니면 ('시행 지남', 회색)."""
    if days is None:
        return "시행일 미상", MUTED
    if days < 0:
        return "시행 지남", MUTED
    for limit, color, name in URGENCY_STEPS:
        if days <= limit:
            return name, color
    return "180일 이후", URGENCY_FAR


def timeline_upcoming(items, default_name: str = "", title: str = "시행 예정 개정 타임라인",
                      today: date | None = None, height: int | None = None,
                      max_items: int = 40) -> go.Figure | None:
    """
    시행 예정 개정을 시행일 축에 점으로 찍는다.
    items: [{name|법령명, enforce_date|enforce_ymd, change_type, dept, proclaim_date}]
    """
    today = today or today_kst()
    rows = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        d = _as_date(it.get("enforce_ymd")) or _as_date(it.get("enforce_date"))
        if not d:
            continue
        name = str(it.get("name") or it.get("법령명") or default_name or "법령").strip()
        days = (d - today).days
        rows.append({
            "name": name or "법령", "date": d, "days": days,
            "change_type": str(it.get("change_type") or ""),
            "dept": str(it.get("dept") or ""),
            "proclaim": str(it.get("proclaim_date") or ""),
        })
    if not rows:
        return None
    rows.sort(key=lambda r: (r["date"], r["name"]))
    rows = rows[: max(1, max_items)]
    names = []
    for r in rows:
        if r["name"] not in names:
            names.append(r["name"])
    height = height or max(260, 42 * len(names) + 130)

    xs = [r["date"] for r in rows]
    ys = [r["name"] for r in rows]
    colors = [urgency_of(r["days"])[1] for r in rows]
    labels = [f"D-{r['days']}" if r["days"] >= 0 else f"D+{abs(r['days'])}" for r in rows]
    custom = [[r["name"], r["date"].strftime("%Y.%m.%d"), label, r["change_type"],
               r["dept"], r["proclaim"]] for r, label in zip(rows, labels)]

    fig = go.Figure(
        go.Scatter(
            x=xs, y=ys, mode="markers+text", text=labels, textposition="top center",
            textfont=dict(size=11, color=INK),
            marker=dict(size=15, color=colors, symbol="diamond",
                        line=dict(color="#FFFFFF", width=1.5)),
            customdata=custom,
            hovertemplate="<b>%{customdata[0]}</b><br>시행 %{customdata[1]} (%{customdata[2]})"
                          "<br>%{customdata[3]} · %{customdata[4]}<extra></extra>",
        )
    )
    # 오늘 기준선
    fig.add_shape(type="line", x0=today, x1=today, y0=0, y1=1, yref="paper",
                  line=dict(color=MUTED, width=1.2, dash="dot"))
    fig.add_annotation(x=today, y=1, yref="paper", yanchor="bottom", showarrow=False,
                       text="오늘", font=dict(size=11, color=MUTED))
    _base_layout(fig, title, height)
    earliest = min(r["date"] for r in rows)
    latest = max(r["date"] for r in rows)
    left = min(today, earliest) - timedelta(days=20)
    right = max(latest, today) + timedelta(days=30)
    if left >= right:
        right = left + timedelta(days=60)
    fig.update_xaxes(type="date", showgrid=True, gridcolor=GRID, zeroline=False,
                     range=[left, right], title_text="시행일")
    fig.update_yaxes(showgrid=False, autorange="reversed")
    return fig


def _item_date(it) -> date | None:
    """시행예정 항목에서 시행일을 꺼낸다(enforce_ymd·enforce_date 모두 허용)."""
    if not isinstance(it, dict):
        return None
    return _as_date(it.get("enforce_ymd")) or _as_date(it.get("enforce_date"))


def soon_count(items, within: int = 30, today: date | None = None) -> int:
    """시행이 `within`일 안으로 다가온 개정 건수(요약 카드·경고에 쓴다)."""
    today = today or today_kst()
    total = 0
    for it in items or []:
        d = _item_date(it)
        if d and 0 <= (d - today).days <= within:
            total += 1
    return total


def timeline_legend_rows(items, today: date | None = None) -> list[dict]:
    """타임라인 범례용 임박도별 건수(화면 캡션·보고서에 쓴다)."""
    today = today or today_kst()
    counts: Counter[str] = Counter()
    for it in items or []:
        if not isinstance(it, dict):
            continue
        d = _item_date(it)
        if not d:
            continue
        counts[urgency_of((d - today).days)[0]] += 1
    rows = [{"label": name, "count": counts[name], "color": color}
            for _limit, color, name in URGENCY_STEPS if counts.get(name)]
    if counts.get("180일 이후"):
        rows.append({"label": "180일 이후", "count": counts["180일 이후"],
                     "color": URGENCY_FAR})
    return rows


# ------------------------------------------------------------------
# 네트워크 그래프
# ------------------------------------------------------------------
def network_figure(nodes: list[dict], edges: list[dict], title: str = "",
                   height: int = 420) -> go.Figure | None:
    """
    노드·엣지 목록으로 인터랙티브 네트워크를 그린다.
    nodes: [{id, label, x, y, color?, size?, hover?}]
    edges: [{source, target, color?, width?, dash?}]
    """
    nodes = [n for n in nodes or [] if n.get("id")]
    if not nodes:
        return None
    by_id = {n["id"]: n for n in nodes}

    fig = go.Figure()
    groups: dict[tuple, list[dict]] = {}
    for e in edges or []:
        if not isinstance(e, dict):
            continue
        if e.get("source") not in by_id or e.get("target") not in by_id:
            continue
        key = (str(e.get("color") or EDGE), float(e.get("width") or 1.4),
               str(e.get("dash") or "solid"))
        groups.setdefault(key, []).append(e)

    for (color, width, dash), group in groups.items():
        xs, ys = [], []
        for e in group:
            s, t = by_id[e["source"]], by_id[e["target"]]
            xs += [s["x"], t["x"], None]
            ys += [s["y"], t["y"], None]
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="lines", line=dict(color=color, width=width, dash=dash),
            hoverinfo="skip", showlegend=False,
        ))

    fig.add_trace(go.Scatter(
        x=[n["x"] for n in nodes], y=[n["y"] for n in nodes],
        mode="markers+text",
        marker=dict(
            size=[float(n.get("size") or 30) for n in nodes],
            color=[n.get("color") or NAVY_LIGHT for n in nodes],
            line=dict(color="#FFFFFF", width=2),
        ),
        text=[n.get("label", "") for n in nodes],
        textposition="bottom center",
        textfont=dict(size=11, color=INK),
        customdata=[[n.get("hover", "") or n.get("label", "")] for n in nodes],
        hovertemplate="%{customdata[0]}<extra></extra>",
        showlegend=False,
    ))
    _base_layout(fig, title, height)
    fig.update_xaxes(visible=False, range=[-1.45, 1.45])
    fig.update_yaxes(visible=False, range=[-1.35, 1.35], scaleanchor=None)
    fig.update_layout(dragmode="pan")
    return fig


def _node_color(status: str) -> str:
    text = str(status or "")
    if "오류" in text:
        return NODE_ERROR
    if text.startswith("확인") or text == "확인":
        return NODE_OK
    if "안 됨" in text or "없음" in text:
        return NODE_MISSING
    return NODE_UNKNOWN


def system_graph(system: dict | None, title: str = "법령 체계 관계망 (법률 → 시행령 → 시행규칙)",
                 height: int = 380) -> go.Figure | None:
    """법률→시행령→시행규칙 3단 체계를 네트워크로 그린다. 위임조문이 있으면 엣지에 건수를 붙인다."""
    nodes_in = (system or {}).get("nodes") or []
    nodes_in = [n for n in nodes_in if isinstance(n, dict) and n.get("name")]
    if not nodes_in:
        return None
    role_x = {"법률": -1.0, "시행령": 0.0, "시행규칙": 1.0}
    nodes, edges = [], []
    placed: dict[str, dict] = {}
    by_role: dict[str, dict] = {}
    for i, n in enumerate(nodes_in[:3]):
        role = str(n.get("role") or "기타")
        x = role_x.get(role, -1.0 + i)
        label = f"{role}\n{truncate(str(n.get('name')), 20)}"
        hover = (f"<b>{n.get('name')}</b><br>{role} · {n.get('status', '')}"
                 f"<br>시행 {n.get('enforce_date') or '-'}"
                 f"<br>{n.get('change_type') or ''} {n.get('dept') or ''}")
        node = {
            "id": role, "label": label, "x": x, "y": 0.0,
            "color": _node_color(n.get("status", "")),
            "size": 54 if role == "법률" else 44,
            "hover": hover,
        }
        nodes.append(node)
        placed[role] = node
        by_role[role] = n

    order = ["법률", "시행령", "시행규칙"]
    delegation_count = len((system or {}).get("delegation") or [])
    for a, b in zip(order, order[1:]):
        if a in placed and b in placed:
            missing = by_role.get(b, {}).get("status") != "확인"
            edges.append({
                "source": a, "target": b,
                "color": EDGE if missing else NAVY_LIGHT,
                "width": 1.6 if not missing else 1.2,
                "dash": "dot" if missing else "solid",
            })
    fig = network_figure(nodes, edges, title, height)
    if fig is not None and delegation_count:
        fig.add_annotation(x=0.0, y=-0.85, showarrow=False,
                           text=f"위임조문 3단비교 {delegation_count}건",
                           font=dict(size=11, color=MUTED))
    if fig is not None:
        fig.update_layout(margin=dict(l=8, r=8, t=44, b=28))
    return fig


def citation_network(citations, max_laws: int = 7, max_articles: int = 5,
                     title: str = "문서 인용 관계망 (문서 → 법령 → 조문)",
                     height: int = 440) -> go.Figure | None:
    """문서가 어떤 법령의 어떤 조문을 인용하는지 관계망으로 그린다."""
    by_law: dict[str, list[str]] = {}
    for c in citations or []:
        if not isinstance(c, dict):
            continue
        law = str(c.get("law") or "").strip()
        if not law:
            continue
        label = str(c.get("label") or c.get("article") or "").strip()
        by_law.setdefault(law, [])
        if label:
            by_law[law].append(label)
    if not by_law:
        return None
    ranked = sorted(by_law.items(), key=lambda kv: (-len(kv[1]), kv[0]))[: max(1, max_laws)]
    nodes = [{"id": "doc", "label": "문서", "x": 0.0, "y": 0.0, "color": NAVY,
              "size": 56, "hover": "<b>검사한 문서</b><br>인용 관계를 표시합니다"}]
    edges = []
    palette = [NAVY_LIGHT, "#2F5597", "#3B6FB6", "#5B8AC9", "#7BA6DB", "#4C7A9E", "#6B8F71"]
    for i, (law, arts) in enumerate(ranked):
        angle = (2 * math.pi * i / max(len(ranked), 1)) - math.pi / 2
        lx, ly = 0.95 * math.cos(angle), 0.95 * math.sin(angle)
        color = palette[i % len(palette)]
        nodes.append({
            "id": f"law::{law}", "label": truncate(law, 18), "x": lx, "y": ly,
            "color": color, "size": 40,
            "hover": f"<b>{law}</b><br>인용 {len(arts)}건",
        })
        edges.append({"source": "doc", "target": f"law::{law}", "color": EDGE, "width": 1.3})
        counter = Counter(arts)
        shown = counter.most_common(max(1, max_articles))
        for j, (art, n) in enumerate(shown):
            spread = math.pi / 3
            offset = (j - (len(shown) - 1) / 2) * (spread / max(len(shown), 1))
            a2 = angle + offset
            ax, ay = lx + 0.42 * math.cos(a2), ly + 0.42 * math.sin(a2)
            nodes.append({
                "id": f"art::{law}::{art}", "label": f"{truncate(art, 12)}",
                "x": ax, "y": ay, "color": "#F1F5F9", "size": 24,
                "hover": f"<b>{law}</b> {art}<br>인용 {n}건",
            })
            edges.append({"source": f"law::{law}", "target": f"art::{law}::{art}",
                          "color": color, "width": 1.0})
    return network_figure(nodes, edges, title, height)
