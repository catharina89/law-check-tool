# -*- coding: utf-8 -*-
"""
lawcheck.ui — 화면 스타일·HTML 조각
==================================
Streamlit 화면과 HTML 보고서가 함께 쓰는 시각 요소를 문자열로 만든다.

- `CSS`: 앱에 주입하는 스타일시트(KPI 카드·상태 배지·빈 상태·Diff 카드·표 가독성)
- `REPORT_CSS`: 내려받는 HTML 보고서용 최소 스타일(앱 스타일과 같은 색 체계)
- 카드·배지·범례·막대 목록·신구 Diff 등 조각 함수

Streamlit에 의존하지 않는 순수 함수라 단위 테스트에서 문자열을 그대로 검사할 수 있다.
모든 사용자 입력은 `html.escape`로 이스케이프한다.
"""
from __future__ import annotations

import difflib
import html as html_lib
import re

from .config import STATUS_EMOJI, STATUS_STYLE, STATUS_TEXT

# ------------------------------------------------------------------
# 색 체계
# ------------------------------------------------------------------
TONE_COLORS = {
    "navy": "#1F3864",
    "ok": "#059669",
    "warn": "#D97706",
    "bad": "#DC2626",
    "info": "#2563EB",
    "muted": "#64748B",
}


def _pill_class(bucket: str) -> str:
    return f"lc-{bucket}" if bucket in STATUS_STYLE else "lc-muted"


def _pill_rule(bucket: str) -> str:
    fill, font = STATUS_STYLE[bucket]
    return f"  .lc-pill.lc-{bucket} {{ background:{fill}; color:{font}; }}"


def _pill_rules() -> str:
    rules = [_pill_rule(b) for b in STATUS_STYLE]
    rules.append("  .lc-pill.lc-muted { background:#E2E8F0; color:#334155; }")
    return "\n".join(rules)


# ------------------------------------------------------------------
# 스타일시트
# ------------------------------------------------------------------
CSS = """
<style>
  :root {
    --lc-navy:#1F3864; --lc-navy-2:#2F5597; --lc-ink:#1F2937; --lc-muted:#64748B;
    --lc-line:#E2E8F0; --lc-bg:#F8FAFC;
  }
  .block-container { padding-top: 2.0rem; padding-bottom: 3rem; max-width: 1320px; }
  h1, h2, h3 { color: var(--lc-navy); letter-spacing: -0.01em; }
  h1 { font-size: 1.9rem; }
  /* ── 표 가독성 ── */
  [data-testid="stDataFrame"] { color: #1f2937; border:1px solid var(--lc-line); border-radius:10px; }
  [data-testid="stDataFrame"] div[role="gridcell"] { color: #1f2937 !important; }
  [data-testid="stDataFrame"] a { color: #075985 !important; }
  /* ── KPI(지표) 카드 ── */
  [data-testid="stMetric"] {
      background:#FFFFFF; border:1px solid var(--lc-line); border-radius:14px;
      padding:14px 16px; box-shadow:0 1px 2px rgba(15,23,42,.05);
  }
  [data-testid="stMetricLabel"] p { font-size:.78rem; color:var(--lc-muted); font-weight:600; }
  [data-testid="stMetricValue"] { font-size:1.45rem; color:var(--lc-navy); font-weight:700; }
  .lc-kpi-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(148px,1fr));
                 gap:10px; margin:4px 0 12px; }
  .lc-kpi { background:#FFFFFF; border:1px solid var(--lc-line); border-left:4px solid var(--lc-navy);
            border-radius:12px; padding:12px 14px; box-shadow:0 1px 2px rgba(15,23,42,.04); }
  .lc-kpi .lc-kpi-label { font-size:.78rem; color:var(--lc-muted); font-weight:600; }
  .lc-kpi .lc-kpi-value { font-size:1.45rem; color:#0F172A; font-weight:700; line-height:1.25; }
  .lc-kpi .lc-kpi-hint { font-size:.74rem; color:#94A3B8; margin-top:2px; }
  /* ── 상태 배지(pill) ── */
  .lc-badge, .lc-pill {
      display:inline-block; padding:3px 10px; border-radius:999px;
      font-size:.78rem; font-weight:600; margin-right:4px; line-height:1.5;
  }
  .lc-pills { display:flex; flex-wrap:wrap; gap:6px; margin:2px 0 12px; }
  .lc-pills .lc-pill { margin-right:0; }
  .lc-pill .lc-pill-count { font-weight:800; margin-left:4px; }
__PILL_RULES__
  /* ── 구역 제목 ── */
  .lc-section { display:flex; align-items:baseline; gap:10px; border-left:4px solid var(--lc-navy);
                padding-left:10px; margin:20px 0 8px; }
  .lc-section .lc-section-title { font-size:1.05rem; font-weight:700; color:var(--lc-navy); }
  .lc-section .lc-section-cap { font-size:.8rem; color:var(--lc-muted); }
  /* ── 빈 상태 ── */
  .lc-empty { border:1px dashed #CBD5E1; background:var(--lc-bg); border-radius:14px;
              padding:22px 18px; text-align:center; color:var(--lc-muted); margin:6px 0 12px; }
  .lc-empty .lc-empty-icon { font-size:1.7rem; }
  .lc-empty .lc-empty-title { font-weight:700; color:#334155; margin:6px 0 2px; font-size:.95rem; }
  .lc-empty .lc-empty-body { font-size:.82rem; }
  /* ── 막대 목록 ── */
  .lc-bars { display:flex; flex-direction:column; gap:6px; margin:4px 0 10px; }
  .lc-bar-row { display:grid; grid-template-columns:minmax(96px,34%) 1fr auto;
                gap:8px; align-items:center; font-size:.82rem; }
  .lc-bar-track { background:#F1F5F9; border-radius:999px; height:10px; overflow:hidden; }
  .lc-bar-fill { height:100%; border-radius:999px; }
  .lc-bar-count { color:var(--lc-muted); font-variant-numeric:tabular-nums; }
  /* ── 신구 Diff 뷰어 ── */
  .lc-diff { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
  .lc-diff-card { background:#FFFFFF; border:1px solid var(--lc-line); border-radius:12px;
                  padding:10px 12px; margin-bottom:10px; }
  .lc-diff-head { display:flex; flex-wrap:wrap; gap:8px; align-items:center;
                  font-weight:700; font-size:.9rem; margin-bottom:8px; color:var(--lc-navy); }
  .lc-diff-col { background:var(--lc-bg); border-radius:8px; padding:8px 10px;
                 font-size:.82rem; line-height:1.6; white-space:pre-wrap; word-break:break-word; }
  .lc-diff-col .lc-col-title { font-size:.72rem; font-weight:700; color:var(--lc-muted);
                               margin-bottom:4px; letter-spacing:.02em; }
  .lc-del { background:#FEE2E2; color:#7F1D1D; text-decoration:line-through;
            border-radius:3px; padding:0 2px; }
  .lc-ins { background:#D1FAE5; color:#065F46; font-weight:600; border-radius:3px; padding:0 2px; }
  .lc-eq { color:#334155; }
  /* ── 기타 ── */
  .lc-small { font-size:0.82rem; color:#6b7280; }
  .lc-note { background:#f8fafc; border-left:3px solid #1F3864; padding:8px 12px;
             border-radius:4px; font-size:0.86rem; }
  .lc-legend { display:flex; flex-wrap:wrap; gap:10px; font-size:.78rem; color:var(--lc-muted); }
  .lc-legend span.dot { display:inline-block; width:9px; height:9px; border-radius:50%;
                        margin-right:4px; }
  @media (max-width: 900px) { .lc-diff { grid-template-columns:1fr; } }
</style>
""".replace("__PILL_RULES__", _pill_rules())

REPORT_CSS = """
 .lc-kpi-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr));
                gap:10px; margin:12px 0 18px; }
 .lc-kpi { background:#fff; border:1px solid #E2E8F0; border-left:4px solid #1F3864;
           border-radius:10px; padding:10px 12px; }
 .lc-kpi .lc-kpi-label { font-size:11px; color:#64748B; font-weight:600; }
 .lc-kpi .lc-kpi-value { font-size:19px; color:#0F172A; font-weight:700; }
 .lc-kpi .lc-kpi-hint { font-size:10px; color:#94A3B8; }
 .lc-pills { display:flex; flex-wrap:wrap; gap:6px; margin:6px 0 14px; }
 .lc-diff { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
 .lc-diff-card { border:1px solid #E2E8F0; border-radius:10px; padding:10px 12px; margin-bottom:10px; }
 .lc-diff-head { font-weight:700; font-size:12px; color:#1F3864; margin-bottom:6px; }
 .lc-diff-col { background:#F8FAFC; border-radius:8px; padding:8px 10px; font-size:12px;
                line-height:1.6; white-space:pre-wrap; }
 .lc-diff-col .lc-col-title { font-size:10px; font-weight:700; color:#64748B; }
 .lc-del { background:#FEE2E2; color:#7F1D1D; text-decoration:line-through; }
 .lc-ins { background:#D1FAE5; color:#065F46; font-weight:600; }
 .lc-bar-row { display:grid; grid-template-columns:minmax(120px,36%) 1fr auto; gap:8px;
               align-items:center; font-size:12px; margin:4px 0; }
 .lc-bar-track { background:#F1F5F9; border-radius:999px; height:9px; overflow:hidden; }
 .lc-bar-fill { height:100%; border-radius:999px; }
 .lc-bar-count { color:#64748B; }
 .lc-section { border-left:4px solid #1F3864; padding-left:10px; font-size:15px;
               font-weight:700; color:#1F3864; margin:22px 0 8px; }
 @media (max-width: 760px) { .lc-diff { grid-template-columns:1fr; } }
"""


# ------------------------------------------------------------------
# 문자열 조각
# ------------------------------------------------------------------
def esc(value) -> str:
    """HTML 이스케이프(None은 빈 문자열)."""
    return html_lib.escape("" if value is None else str(value))


def pill(label: str, bucket: str = "", count: int | None = None) -> str:
    """상태 배지 하나."""
    cls = _pill_class(bucket) if bucket else "lc-muted"
    body = f"<span class='lc-pill {cls}'>{esc(label)}"
    if count is not None:
        body += f"<span class='lc-pill-count'>{esc(count)}</span>"
    return body + "</span>"


def status_pills(rows, empty: str = "") -> str:
    """[{label, bucket, count}] → 배지 줄. 비면 empty 문구(또는 빈 문자열)."""
    pills = [pill(r.get("label", ""), r.get("bucket", ""), r.get("count"))
             for r in rows or [] if r]
    if not pills:
        return f"<div class='lc-small'>{esc(empty)}</div>" if empty else ""
    return "<div class='lc-pills'>" + "".join(pills) + "</div>"


def kpi_cards(cards) -> str:
    """[{label, value, hint, tone}] → KPI 카드 그리드."""
    items = []
    for c in cards or []:
        if not c:
            continue
        tone = TONE_COLORS.get(str(c.get("tone") or "navy"), TONE_COLORS["navy"])
        hint = c.get("hint") or ""
        items.append(
            f"<div class='lc-kpi' style='border-left-color:{tone}'>"
            f"<div class='lc-kpi-label'>{esc(c.get('label', ''))}</div>"
            f"<div class='lc-kpi-value' style='color:{tone}'>{esc(c.get('value', '-'))}</div>"
            + (f"<div class='lc-kpi-hint'>{esc(hint)}</div>" if hint else "")
            + "</div>"
        )
    if not items:
        return ""
    return "<div class='lc-kpi-grid'>" + "".join(items) + "</div>"


def section(title: str, caption: str = "") -> str:
    """왼쪽 강조선이 있는 구역 제목."""
    cap = f"<span class='lc-section-cap'>{esc(caption)}</span>" if caption else ""
    return (f"<div class='lc-section'><span class='lc-section-title'>{esc(title)}</span>"
            f"{cap}</div>")


def empty_state(title: str, body: str = "", icon: str = "🗂️") -> str:
    """데이터가 없을 때 보여 주는 안내 카드."""
    body_html = f"<div class='lc-empty-body'>{esc(body)}</div>" if body else ""
    return (f"<div class='lc-empty'><div class='lc-empty-icon'>{esc(icon)}</div>"
            f"<div class='lc-empty-title'>{esc(title)}</div>{body_html}</div>")


def legend(items=None) -> str:
    """색 범례. items: [{label, color}] (없으면 상태 색 전체)."""
    if items is None:
        items = [{"label": f"{STATUS_EMOJI[b]} {STATUS_TEXT[b]}", "color": STATUS_STYLE[b][0]}
                 for b in ("ok", "alias", "renamed", "mismatch", "notfound")]
    chips = "".join(
        f"<span><span class='dot' style='background:{esc(i.get('color', '#CBD5E1'))}'></span>"
        f"{esc(i.get('label', ''))}</span>"
        for i in items or [] if i
    )
    return f"<div class='lc-legend'>{chips}</div>" if chips else ""


def bar_list(rows, max_value: int | None = None) -> str:
    """
    [{label, count, color}] → 가로 막대 목록(차트를 못 쓰는 곳·보고서용).
    """
    rows = [r for r in rows or [] if r]
    if not rows:
        return ""
    top = max_value or max(int(r.get("count") or 0) for r in rows) or 1
    out = []
    for r in rows:
        count = int(r.get("count") or 0)
        width = max(2.0, 100.0 * count / top)
        color = r.get("color") or "#1F3864"
        out.append(
            "<div class='lc-bar-row'>"
            f"<div>{esc(r.get('label', ''))}</div>"
            "<div class='lc-bar-track'>"
            f"<div class='lc-bar-fill' style='width:{width:.1f}%;background:{esc(color)}'></div>"
            "</div>"
            f"<div class='lc-bar-count'>{count}건</div>"
            "</div>"
        )
    return "<div class='lc-bars'>" + "".join(out) + "</div>"


# ------------------------------------------------------------------
# 신구 Diff
# ------------------------------------------------------------------
_TOKEN_RE = re.compile(r"\S+\s*")


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text or "")


def word_diff(old: str, new: str) -> tuple[str, str]:
    """
    구·신 문구를 단어 단위로 비교해 (구 HTML, 신 HTML)을 돌려준다.
    추가는 초록(<span class='lc-ins'>), 삭제는 빨강 취소선(<span class='lc-del'>).
    """
    a, b = _tokens(old), _tokens(new)
    if not a and not b:
        return "", ""
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    old_parts: list[str] = []
    new_parts: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        seg_a, seg_b = "".join(a[i1:i2]), "".join(b[j1:j2])
        if tag == "equal":
            old_parts.append(f"<span class='lc-eq'>{esc(seg_a)}</span>")
            new_parts.append(f"<span class='lc-eq'>{esc(seg_b)}</span>")
        elif tag == "delete":
            old_parts.append(f"<span class='lc-del'>{esc(seg_a)}</span>")
        elif tag == "insert":
            new_parts.append(f"<span class='lc-ins'>{esc(seg_b)}</span>")
        else:
            if seg_a:
                old_parts.append(f"<span class='lc-del'>{esc(seg_a)}</span>")
            if seg_b:
                new_parts.append(f"<span class='lc-ins'>{esc(seg_b)}</span>")
    return "".join(old_parts), "".join(new_parts)


_NONE_CELL = "<span class='lc-eq'>(없음)</span>"


def diff_html(old: str, new: str, old_title: str = "이전(구)", new_title: str = "현행(신)") -> str:
    """두 문구를 나란히 놓은 Diff 카드."""
    old_html, new_html = word_diff(old, new)
    return (
        "<div class='lc-diff'>"
        f"<div class='lc-diff-col'><div class='lc-col-title'>{esc(old_title)}</div>"
        f"{old_html or _NONE_CELL}</div>"
        f"<div class='lc-diff-col'><div class='lc-col-title'>{esc(new_title)}</div>"
        f"{new_html or _NONE_CELL}</div>"
        "</div>"
    )


_DIFF_TONE = {"신설": ("ok", "#D1FAE5", "#065F46"), "삭제": ("bad", "#FEE2E2", "#7F1D1D"),
              "변경": ("warn", "#FEF3C7", "#78350F")}


def diff_cards(changes, limit: int = 40, empty_body: str = "") -> str:
    """
    신구 비교 결과([{조문, 구분, 현행, 이전}]) → 카드 목록.
    추가는 초록, 삭제는 빨강, 변경은 단어 단위 하이라이트.
    """
    rows = [c for c in changes or [] if isinstance(c, dict)]
    if not rows:
        return empty_state("신구 비교 결과가 없습니다", empty_body or "비교할 변경 조문이 없습니다", "🔀")
    cards = []
    for c in rows[: max(1, limit)]:
        kind = str(c.get("구분") or "")
        _tone, fill, font = _DIFF_TONE.get(kind, ("info", "#E0E7FF", "#312E81"))
        judge = (f"<span class='lc-pill' style='background:{fill};color:{font}'>"
                 f"{esc(kind or '변경')}</span>")
        old = str(c.get("이전") or "")
        new = str(c.get("현행") or "")
        cards.append(
            "<div class='lc-diff-card'>"
            f"<div class='lc-diff-head'>⚖️ {esc(c.get('조문') or '조문')} {judge}</div>"
            + diff_html(old, new)
            + "</div>"
        )
    if len(rows) > limit:
        cards.append(f"<div class='lc-small'>…외 {len(rows) - limit}건</div>")
    return "".join(cards)


def note(text: str) -> str:
    """왼쪽 강조선 안내 상자."""
    return f"<div class='lc-note'>{esc(text)}</div>"
