# -*- coding: utf-8 -*-
"""
lawcheck.report — 결과 표·파일 내보내기
=====================================
화면(DataFrame)과 파일(엑셀·CSV·Markdown·HTML·JSON) 출력을 담당한다.
"""
from __future__ import annotations

import html as html_lib
import io
import json
from datetime import datetime

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import charts as CH
from . import ui as U
from .config import APP_NAME, APP_VERSION, DISCLAIMER, STATUS_STYLE
from .utils import format_date, now_kst, truncate

# ------------------------------------------------------------------
# 색상
# ------------------------------------------------------------------
_BUCKET_FILL = {k: v[0].lstrip("#") for k, v in STATUS_STYLE.items()}
_BUCKET_FONT = {k: v[1].lstrip("#") for k, v in STATUS_STYLE.items()}
_HEADER_FILL = "1F3864"
_HEADER_FONT = "FFFFFF"
_BORDER = Side(style="thin", color="D0D7E2")


# ------------------------------------------------------------------
# DataFrame
# ------------------------------------------------------------------
NAME_COLUMNS = [
    "입력 명칭", "입력 구분", "검사 결과", "상태", "검색된 정식명칭", "최근 제개정",
    "공포일자", "최신 시행일자", "시행 예정 개정", "소관부처", "문서 내 언급",
    "조치 안내", "유사 검색 후보", "공식 원문", "문맥 발췌",
]

ARTICLE_COLUMNS = [
    "법령명(문서)", "조문(문서)", "조문 검증 결과", "상태", "정식 법령명", "조문",
    "조문 제목", "조문 시행일자", "조문 변경 표시", "항·호 확인", "인용 항·호 내용", "조문 내용",
    "안내", "문서 속 문맥", "공식 원문",
]


def names_dataframe(checks: list) -> pd.DataFrame:
    rows = [c.to_row() for c in checks]
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=NAME_COLUMNS)
    for col in NAME_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    ordered = NAME_COLUMNS + [c for c in df.columns if c not in NAME_COLUMNS]
    df = df[ordered]
    # 값이 모두 비어 있는 보조 열은 화면에서 숨긴다
    return df


def articles_dataframe(checks: list) -> pd.DataFrame:
    rows = [c.to_row() for c in checks]
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=ARTICLE_COLUMNS)
    for col in ARTICLE_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    ordered = ARTICLE_COLUMNS + [c for c in df.columns if c not in ARTICLE_COLUMNS]
    return df[ordered]


def upcoming_dataframe(items: list, name: str = "") -> pd.DataFrame:
    rows = []
    for it in items or []:
        d = it.get("enforce_ymd") or format_date(it.get("enforce_date"))
        rows.append({
            "법령명": it.get("name") or name,
            "시행일자": format_date(it.get("enforce_date")),
            "D-day": (d - now_kst().date()).days if hasattr(d, "year") else "",
            "공포일자": format_date(it.get("proclaim_date")),
            "공포번호": it.get("proclaim_no", ""),
            "제개정구분": it.get("change_type", ""),
            "소관부처": it.get("dept", ""),
        })
    return pd.DataFrame(rows)


def system_dataframe(nodes: list) -> pd.DataFrame:
    rows = []
    for n in nodes or []:
        rows.append({
            "단계": n.get("role", ""),
            "법령명": n.get("name", ""),
            "확인 결과": n.get("status", ""),
            "시행일자": format_date(n.get("enforce_date")),
            "최근 제개정": n.get("change_type", ""),
            "소관부처": n.get("dept", ""),
            "비고": n.get("near", "") or n.get("error", ""),
            "공식 원문": n.get("url", ""),
        })
    return pd.DataFrame(rows)


def delegation_dataframe(rows: list) -> pd.DataFrame:
    return pd.DataFrame([{
        "조문": r.get("article", ""),
        "조문 제목": r.get("title", ""),
        "법률": truncate(r.get("law_text", ""), 400),
        "시행령": truncate(r.get("decree_text", ""), 400),
        "시행규칙": truncate(r.get("rule_text", ""), 400),
        "위임 행정규칙": truncate(r.get("admin_rule", ""), 200),
    } for r in rows or []])


def diff_dataframe(changes: list) -> pd.DataFrame:
    return pd.DataFrame([{
        "조문": c.get("조문", ""),
        "구분": c.get("구분", ""),
        "현행": c.get("현행", ""),
        "이전": c.get("이전", ""),
    } for c in changes or []])


def annex_dataframe(items: list) -> pd.DataFrame:
    return pd.DataFrame([{
        "법령명": a.get("law", ""),
        "별표·서식": a.get("label", ""),
        "문서 속 문맥": a.get("context", ""),
    } for a in items or []])


def summary_dataframe(rows: list[tuple]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["항목", "내용"])


# ------------------------------------------------------------------
# 엑셀
# ------------------------------------------------------------------
def _style_sheet(ws, df: pd.DataFrame, status_col: str | None) -> None:
    headers = [str(c) for c in df.columns]
    for idx, name in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=idx, value=name)
        cell.fill = PatternFill("solid", fgColor=_HEADER_FILL)
        cell.font = Font(color=_HEADER_FONT, bold=True, size=10)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(bottom=_BORDER)
    ws.row_dimensions[1].height = 26
    ws.freeze_panes = "A2"
    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions

    widths = []
    for col_idx, col_name in enumerate(df.columns, start=1):
        values = [str(col_name)] + [str(v) for v in df[col_name].tolist()[:200]]
        width = max((min(len(v), 60) for v in values), default=10) + 3
        widths.append(min(max(width, 10), 52))
        ws.column_dimensions[get_column_letter(col_idx)].width = widths[-1]

    status_idx = headers.index(status_col) + 1 if status_col and status_col in headers else None
    for r in range(2, ws.max_row + 1):
        bucket = ""
        if status_idx:
            bucket = _bucket_of_label(str(ws.cell(row=r, column=status_idx).value or ""))
        if bucket:
            fill = PatternFill("solid", fgColor=_BUCKET_FILL.get(bucket, "FFFFFF"))
            font = Font(color=_BUCKET_FONT.get(bucket, "000000"), size=10)
            for c in range(1, len(headers) + 1):
                cell = ws.cell(row=r, column=c)
                cell.fill = fill
                cell.font = font
                cell.alignment = Alignment(vertical="top", wrap_text=False)
        # 수식 인젝션 방지: '='로 시작하는 값은 문자열로 고정
        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=r, column=c)
            if isinstance(cell.value, str) and cell.value.startswith(("=", "+", "@")):
                cell.data_type = "s"


def _bucket_of_label(label: str) -> str:
    """상태 라벨(이모지/영문 코드/한글 단어)을 색상 버킷으로 바꿔 준다. 모르면 빈 문자열."""
    mapping = {
        "✅": "ok", "🔵": "corrected", "🟣": "alias", "🟠": "renamed",
        "❗": "mismatch", "⛔": "abolished", "⚠️": "notfound", "🕓": "upcoming",
    }
    text = str(label or "").strip()
    for emoji, bucket in mapping.items():
        if text.startswith(emoji):
            return bucket
    if text in STATUS_STYLE:
        return text
    words = {
        "확인": "ok", "일치": "ok", "확인됨": "ok",
        "검색 안 됨": "notfound", "없음": "notfound", "미확인": "notfound",
        "오류": "error", "확인 필요": "notfound",
    }
    return words.get(text, "")


def to_excel(sheets: dict[str, pd.DataFrame]) -> bytes:
    """여러 시트를 가진 엑셀 파일 바이트."""
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            if df is None:
                continue
            safe_name = str(sheet_name)[:31]
            frame = df if isinstance(df, pd.DataFrame) else pd.DataFrame(df)
            frame.to_excel(writer, index=False, sheet_name=safe_name)
            ws = writer.sheets[safe_name]
            status_col = next((c for c in ("검사 결과", "조문 검증 결과", "확인 결과") if c in frame.columns), None)
            _style_sheet(ws, frame, status_col)
    return buffer.getvalue()


def to_csv(df: pd.DataFrame) -> bytes:
    """엑셀에서 열었을 때 수식으로 실행되지 않도록 보정한 CSV."""
    def fix(v):
        if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + v
        return v
    safe = df.apply(lambda col: col.map(fix))
    return safe.to_csv(index=False).encode("utf-8-sig")


def to_json(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str).encode("utf-8")


# ------------------------------------------------------------------
# 보고서
# ------------------------------------------------------------------
def _md_table(df: pd.DataFrame, max_rows: int = 200) -> str:
    if df is None or df.empty:
        return "_(해당 없음)_\n"
    frame = df.head(max_rows).copy()
    cols = [str(c) for c in frame.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for _, row in frame.iterrows():
        cells = []
        for c in frame.columns:
            v = str(row[c]).replace("|", "\\|").replace("\n", " ")
            cells.append(v)
        lines.append("| " + " | ".join(cells) + " |")
    if len(df) > max_rows:
        lines.append(f"\n_…외 {len(df) - max_rows}건_")
    return "\n".join(lines) + "\n"


def _counts(checks: list) -> dict:
    counts: dict[str, int] = {}
    for c in checks:
        counts[c.label] = counts.get(c.label, 0) + 1
    return counts


def report_meta(source: str = "", generated: datetime | None = None) -> dict:
    generated = generated or now_kst()
    return {
        "title": f"{APP_NAME} 결과보고서",
        "version": APP_VERSION,
        "generated": generated.strftime("%Y-%m-%d %H:%M"),
        "source": source or "-",
    }


def build_markdown(names: list, articles: list, *, source: str = "", upcoming: list | None = None,
                   system: dict | None = None, diff: dict | None = None,
                   extra_notes: list[str] | None = None) -> str:
    meta = report_meta(source)
    name_df = names_dataframe(names)
    article_df = articles_dataframe(articles)

    out = [f"# {meta['title']}", ""]
    out.append(f"- 생성 일시: **{meta['generated']}** (KST)")
    out.append(f"- 검사 대상: **{meta['source']}**")
    out.append(f"- 도구 버전: {meta['version']}")
    out.append("")

    if names:
        counts = _counts(names)
        out.append("## 1. 요약")
        out.append("")
        out.append(f"- 검사한 법령·지침 **{len(names)}건**")
        for label, n in sorted(counts.items(), key=lambda x: -x[1]):
            out.append(f"  - {label}: {n}건")
        if articles:
            out.append(f"- 인용 조문 검증 **{len(articles)}건** (문제 {sum(1 for a in articles if a.is_problem)}건)")
        out.append("")

        problems = [c for c in names if c.needs_action]
        out.append("## 2. 조치가 필요한 항목")
        out.append("")
        if problems:
            table = pd.DataFrame([{
                "입력 명칭": c.input_name,
                "결과": c.label,
                "정식 명칭": c.official_name,
                "최신 시행일자": format_date(c.enforce_date),
                "안내": c.note,
            } for c in problems])
            out.append(_md_table(table))
        else:
            out.append("모든 명칭이 현행 법령과 일치하거나 약칭으로만 확인되었습니다.")
            out.append("")

        out.append("## 3. 전체 검사 결과")
        out.append("")
        cols = ["입력 명칭", "검사 결과", "검색된 정식명칭", "최근 제개정", "최신 시행일자",
                "시행 예정 개정", "소관부처", "조치 안내"]
        out.append(_md_table(name_df[[c for c in cols if c in name_df.columns]]))

    if articles:
        out.append("## 4. 인용 조문 검증")
        out.append("")
        cols = ["법령명(문서)", "조문(문서)", "조문 검증 결과", "조문 제목", "조문 시행일자", "안내"]
        out.append(_md_table(article_df[[c for c in cols if c in article_df.columns]]))

    if upcoming:
        out.append("## 5. 시행 예정 개정")
        out.append("")
        out.append(_md_table(upcoming_dataframe(upcoming)))

    if system and system.get("nodes"):
        out.append("## 6. 법령 체계(법률→시행령→시행규칙)")
        out.append("")
        out.append(_md_table(system_dataframe(system["nodes"])))
        if system.get("delegation"):
            out.append("### 위임조문 3단비교")
            out.append("")
            out.append(_md_table(delegation_dataframe(system["delegation"]), max_rows=60))

    if diff and diff.get("changes"):
        out.append("## 7. 신구 조문 비교")
        out.append("")
        cur_date = format_date((diff.get("current") or {}).get("enforce_date"))
        prev_date = format_date((diff.get("previous") or {}).get("enforce_date"))
        out.append(f"- 현행 {cur_date or '-'} vs 직전 {prev_date or '-'}")
        out.append("")
        out.append(_md_table(diff_dataframe(diff["changes"]), max_rows=80))

    if extra_notes:
        out.append("## 참고")
        out.append("")
        for note in extra_notes:
            out.append(f"- {note}")
        out.append("")

    out.append("---")
    out.append("")
    out.append(f"> {DISCLAIMER}")
    out.append("")
    return "\n".join(out)


def build_html(names: list, articles: list, *, source: str = "", upcoming: list | None = None,
               system: dict | None = None, diff: dict | None = None,
               citations: list | None = None) -> str:
    meta = report_meta(source)
    name_df = names_dataframe(names)
    article_df = articles_dataframe(articles)

    def table_html(df: pd.DataFrame, max_rows: int = 200) -> str:
        if df is None or df.empty:
            return "<p class='muted'>(해당 없음)</p>"
        head = "".join(f"<th>{html_lib.escape(str(c))}</th>" for c in df.columns)
        body = []
        for _, row in df.head(max_rows).iterrows():
            cells = []
            for c in df.columns:
                v = html_lib.escape(str(row[c]))
                cls = ""
                if str(c) in ("검사 결과", "조문 검증 결과"):
                    cls = " status"
                cells.append(f"<td class='{cls}'>{v}</td>")
            body.append("<tr>" + "".join(cells) + "</tr>")
        return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"

    counts = _counts(names) if names else {}
    summary_items = "".join(
        f"<li>{html_lib.escape(label)} — <b>{n}건</b></li>" for label, n in
        sorted(counts.items(), key=lambda x: -x[1])
    )
    problems = [c for c in (names or []) if c.needs_action]
    problem_df = pd.DataFrame([{
        "입력 명칭": c.input_name, "결과": c.label, "정식 명칭": c.official_name,
        "최신 시행일자": format_date(c.enforce_date), "안내": c.note,
    } for c in problems]) if problems else pd.DataFrame()

    sections = []
    if names or articles:
        ok_count = sum(1 for c in (names or []) if getattr(c, "is_ok", False))
        problem_count = sum(1 for c in (names or []) if getattr(c, "needs_action", False))
        article_problems = sum(1 for a in (articles or []) if getattr(a, "is_problem", False))
        cards = []
        if names:
            cards += [
                {"label": "검사 건수", "value": f"{len(names)}건", "tone": "navy"},
                {"label": "정상 확인", "value": f"{ok_count}건", "hint": "일치·보정·약칭", "tone": "ok"},
                {"label": "조치 필요", "value": f"{problem_count}건",
                 "hint": "불일치·폐지·미확인", "tone": "bad" if problem_count else "ok"},
            ]
        if articles:
            cards += [
                {"label": "조문 검증", "value": f"{len(articles)}건", "tone": "info"},
                {"label": "조문 문제", "value": f"{article_problems}건",
                 "hint": "변경·삭제·불일치", "tone": "warn" if article_problems else "ok"},
            ]
        if upcoming:
            cards.append({"label": "시행 예정 개정", "value": f"{len(upcoming)}건", "tone": "info"})
        body = [U.kpi_cards(cards)]
        if names:
            body.append("<div class='lc-section'>검증 상태 분포</div>" + U.bar_list(CH.status_rows(names)))
        if articles:
            body.append("<div class='lc-section'>조문 검증 상태</div>" + U.bar_list(CH.article_rows(articles)))
        if citations:
            cites = CH.law_counts(citations)[:10]
            if cites:
                body.append("<div class='lc-section'>법령별 인용 조문 수</div>" + U.bar_list(
                    [{"label": law, "count": n, "color": "#3B5A94"} for law, n in cites]))
        if upcoming:
            urg = CH.timeline_legend_rows(upcoming)
            if urg:
                body.append("<div class='lc-section'>시행 예정 임박도</div>" + U.bar_list(urg))
        sections.append("".join(body))
    if names:
        sections.append("<h2>요약</h2><ul>"
                        f"<li>검사한 법령·지침 <b>{len(names)}건</b></li>{summary_items}"
                        f"<li>인용 조문 검증 <b>{len(articles)}건</b></li></ul>")
        sections.append("<h2>조치가 필요한 항목</h2>" + table_html(problem_df))
        cols = ["입력 명칭", "검사 결과", "검색된 정식명칭", "최근 제개정", "최신 시행일자",
                "시행 예정 개정", "소관부처", "조치 안내"]
        sections.append("<h2>전체 검사 결과</h2>" + table_html(name_df[[c for c in cols if c in name_df.columns]]))
    if articles:
        cols = ["법령명(문서)", "조문(문서)", "조문 검증 결과", "조문 제목", "조문 시행일자", "안내"]
        sections.append("<h2>인용 조문 검증</h2>" + table_html(article_df[[c for c in cols if c in article_df.columns]]))
    if upcoming:
        sections.append("<h2>시행 예정 개정</h2>" + table_html(upcoming_dataframe(upcoming)))
    if system and system.get("nodes"):
        sections.append("<h2>법령 체계</h2>" + table_html(system_dataframe(system["nodes"])))
    if diff and diff.get("changes"):
        sections.append("<h2>신구 조문 비교</h2>" + table_html(diff_dataframe(diff["changes"]), 80)
                        + U.diff_cards(diff["changes"], limit=30))
    elif diff:
        sections.append("<h2>신구 조문 비교</h2>" + table_html(diff_dataframe(diff.get("changes") or []), 80))

    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<title>{html_lib.escape(meta['title'])}</title>
<style>
 body{{font-family:-apple-system,"Malgun Gothic","Apple SD Gothic Neo",sans-serif;margin:32px;color:#1f2937;line-height:1.55}}
 h1{{font-size:22px;margin-bottom:4px}}
 h2{{font-size:17px;margin-top:28px;border-left:4px solid #1F3864;padding-left:8px}}
 .meta{{color:#4b5563;font-size:13px;margin-bottom:18px}}
 table{{border-collapse:collapse;width:100%;font-size:12px;margin-top:8px}}
 th{{background:#1F3864;color:#fff;padding:7px 8px;text-align:left;font-weight:600}}
 td{{border-bottom:1px solid #e5e7eb;padding:6px 8px;vertical-align:top}}
 tr:nth-child(even) td{{background:#f8fafc}}
 .muted{{color:#6b7280;font-size:12px}}
 .status{{font-weight:600}}
 footer{{margin-top:32px;padding-top:12px;border-top:1px solid #e5e7eb;color:#6b7280;font-size:11px}}
{U.REPORT_CSS}
 @media print{{body{{margin:12mm}} h2{{page-break-after:avoid}} table{{page-break-inside:auto}}}}
</style></head><body>
<h1>{html_lib.escape(meta['title'])}</h1>
<div class="meta">생성 {meta['generated']} (KST) · 대상 {html_lib.escape(meta['source'])} · v{meta['version']}</div>
{''.join(sections)}
<footer>{html_lib.escape(DISCLAIMER)}</footer>
</body></html>"""


def summary_rows(names: list, articles: list, source: str = "") -> list[tuple]:
    """엑셀 요약 시트용 (항목, 내용) 목록."""
    rows: list[tuple] = [
        ("생성 일시", now_kst().strftime("%Y-%m-%d %H:%M")),
        ("검사 대상", source or "-"),
        ("도구 버전", APP_VERSION),
        ("검사 건수", f"{len(names)}건"),
    ]
    counts = _counts(names or [])
    for label, n in sorted(counts.items(), key=lambda x: -x[1]):
        rows.append((f"  {label}", f"{n}건"))
    if articles:
        rows.append(("인용 조문 검증", f"{len(articles)}건"))
        art_counts: dict[str, int] = {}
        for a in articles:
            art_counts[a.label] = art_counts.get(a.label, 0) + 1
        for label, n in sorted(art_counts.items(), key=lambda x: -x[1]):
            rows.append((f"  {label}", f"{n}건"))
    rows.append(("유의사항", DISCLAIMER))
    return rows
