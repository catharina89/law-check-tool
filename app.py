# -*- coding: utf-8 -*-
"""
제안요청서 법령·지침 최신화 체크 도구 (v3)
==========================================
국가법령정보센터(law.go.kr) Open API를 실시간으로 조회해
① 제안요청서에 인용된 법령·지침명이 현행 정식 명칭인지
② 인용 조문(제N조 제N항 제N호)이 실제로 존재하는지
③ 상위법↔시행령↔시행규칙 체계와 시행 예정 개정이 있는지
를 한 화면에서 점검한다.

로컬 실행:  streamlit run app.py
배포:       Streamlit Community Cloud에 이 저장소를 연결 (Secrets: LAW_API_OC)
"""
from __future__ import annotations

import hashlib
import os
import pandas as pd
import streamlit as st

from lawcheck import charts as C
from lawcheck import report as R
from lawcheck import ui as U
from lawcheck.api import LawApi
from lawcheck.config import (
    APP_NAME, APP_VERSION, DISCLAIMER, KNOWN_ABOLISHED, KNOWN_RENAMES, LAW_ALIASES, STATUS_STYLE,
)
from lawcheck.extract import extract_annex_refs, extract_citations, extract_law_names, guess_gubun
from lawcheck.httpclient import HttpClient
from lawcheck.textio import (
    SUPPORTED_EXTENSIONS, document_stats, looks_like_proposal, merge_documents, read_document,
)
from lawcheck.utils import format_date, now_kst, truncate
from lawcheck.verify import (
    check_article, check_name, diff_versions, law_system, old_new_table, upcoming_changes,
    verify_articles, verify_names,
)

# ------------------------------------------------------------------
# 기본 설정
# ------------------------------------------------------------------
st.set_page_config(
    page_title=APP_NAME,
    page_icon="📋",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _w() -> dict:
    """Streamlit 버전에 맞는 '가로 꽉 채우기' 인자를 돌려준다(경고 방지)."""
    try:
        major, minor = (int(x) for x in st.__version__.split(".")[:2])
    except Exception:
        return {"use_container_width": True}
    return {"width": "stretch"} if (major, minor) >= (1, 49) else {"use_container_width": True}


W = _w()

# 시각화(Plotly) 공통 설정은 lawcheck.charts 한 곳에서 관리한다.
CHART_CONFIG = C.PLOTLY_CONFIG

st.markdown(U.CSS, unsafe_allow_html=True)

SAMPLE_LAWS = [
    "개인정보 보호법",
    "전자정부법",
    "지능정보화 기본법",
    "국가를 당사자로 하는 계약에 관한 법률",
    "정보통신망법",
    "공공데이터법",
]


# ------------------------------------------------------------------
# 인증값 · API 클라이언트
# ------------------------------------------------------------------
def _secret(name: str) -> str:
    try:
        value = st.secrets.get(name, "")
    except Exception:
        value = ""
    return str(value or os.getenv(name, "")).strip()


@st.cache_data(show_spinner=False)
def _sample_doc() -> str:
    """저장소에 들어 있는 가상 샘플 제안요청서(체험용)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "samples", "sample_제안요청서.txt")
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except Exception:
        return ""


@st.cache_resource(show_spinner=False)
def _api_singleton(oc: str, timeout: int, retries: int, use_disk_cache: bool) -> LawApi:
    http = HttpClient(timeout=timeout, retries=retries, use_disk_cache=use_disk_cache)
    return LawApi(oc, http)


def get_api(oc: str) -> LawApi:
    return _api_singleton(oc, timeout=12, retries=3, use_disk_cache=True)


def _err_text(exc: Exception) -> str:
    """ApiError면 원인별 안내문, 그 밖의 오류면 메시지를 그대로 보여 준다."""
    return getattr(exc, "user_message", None) or str(exc)


def _doc_key(text: str) -> str:
    return hashlib.md5((text or "").encode("utf-8", "ignore")).hexdigest()[:10]


# ------------------------------------------------------------------
# 시각화 · 요약 카드 도우미
# ------------------------------------------------------------------
def _chart(fig, key: str, container=None) -> bool:
    """그림이 있으면 그 자리에 그린다(그릴 것이 없으면 False).

    theme=None: Streamlit 기본 테마가 아닌 차트 자체 스타일(색·글꼴)을 그대로 쓴다.
    """
    if fig is None:
        return False
    (container or st).plotly_chart(fig, key=key, config=CHART_CONFIG, theme=None, **W)
    return True


def _empty_card(title: str, body: str = "", icon: str = "📊") -> None:
    st.markdown(U.empty_state(title, body, icon), unsafe_allow_html=True)


def _upcoming_rows(checks: list) -> list[dict]:
    """법령별 시행 예정 개정을 법령명과 함께 한 줄씩 펼친다(차트·표 공용)."""
    rows = []
    for c in checks or []:
        for u in getattr(c, "upcoming", []) or []:
            row = dict(u)
            row["name"] = row.get("name") or getattr(c, "official_name", "") or getattr(c, "input_name", "")
            rows.append(row)
    return rows


def kpi_html(checks: list, articles: list | None = None,
             upcoming: list | None = None) -> str:
    """검사 결과를 카드 그리드로 요약한다(지표 위젯과 별개로 바로 읽히는 요약)."""
    checks = checks or []
    cards = []
    if checks:
        cards.append({"label": "검사 건수", "value": f"{len(checks)}건", "tone": "navy"})
        ok = sum(1 for c in checks if getattr(c, "is_ok", False))
        bad = sum(1 for c in checks if getattr(c, "needs_action", False))
        cards += [
            {"label": "정상 확인", "value": f"{ok}건", "hint": "일치·약칭·보정", "tone": "ok"},
            {"label": "조치 필요", "value": f"{bad}건", "hint": "불일치·폐지·미확인",
             "tone": "bad" if bad else "ok"},
        ]
    if articles:
        ap = sum(1 for a in articles if getattr(a, "is_problem", False))
        cards += [
            {"label": "조문 검증", "value": f"{len(articles)}건", "tone": "info"},
            {"label": "조문 문제", "value": f"{ap}건", "hint": "변경·삭제·불일치",
             "tone": "warn" if ap else "ok"},
        ]
    if upcoming:
        cards.append({"label": "시행 예정 개정", "value": f"{len(upcoming)}건",
                      "hint": f"30일 이내 {C.soon_count(upcoming)}건", "tone": "info"})
    return U.kpi_cards(cards)


def _latest_result() -> dict:
    """가장 최근 검사 결과를 한 가지 형태로 돌려준다(문서 → 일괄 → 샘플 순)."""
    doc = st.session_state.get("doc_result")
    if doc and doc.get("names"):
        return {"source": doc.get("source", "문서"), "names": doc["names"],
                "articles": doc.get("articles") or [],
                "citations": doc.get("citations") or [], "when": doc.get("when", "")}
    batch = st.session_state.get("batch_result")
    if batch and batch.get("names"):
        return {"source": batch.get("source", "엑셀 목록"), "names": batch["names"],
                "articles": [], "citations": [], "when": batch.get("when", "")}
    cite = st.session_state.get("cite_result")
    if cite:
        return {"source": "인용 조문 직접 검증", "names": [], "articles": cite,
                "citations": [], "when": ""}
    sample = st.session_state.get("sample_result")
    if sample:
        return {"source": "샘플(내장 목록)", "names": sample, "articles": [],
                "citations": [], "when": ""}
    return {}


def render_visuals(checks: list, articles: list | None = None, citations: list | None = None,
                   upcoming: list | None = None, key: str = "vis") -> None:
    """결과 화면 공통 시각화 묶음(도넛·언급 순위·조문 상태·시행 타임라인)."""
    left, right = st.columns(2)
    with left:
        if not _chart(C.donut_status(checks), f"{key}_donut"):
            _empty_card("상태 분포를 그릴 결과가 없습니다", "검사를 실행하면 상태별 분포가 보입니다")
    with right:
        if not _chart(C.bar_mentions(checks), f"{key}_mentions"):
            _empty_card("문서 내 언급 순위가 없습니다",
                        "문서를 올려 검사하면 문서 안에서 자주 인용된 법령을 보여 줍니다", "📄")
    if articles or citations:
        left2, right2 = st.columns(2)
        with left2:
            if not _chart(C.bar_articles(articles), f"{key}_art"):
                _empty_card("조문 검증 결과가 없습니다", "인용 조문을 함께 검증하면 상태가 표시됩니다")
        with right2:
            if not _chart(C.bar_citations(citations), f"{key}_cites"):
                _empty_card("인용 조문 통계가 없습니다", "「법령명」 제N조 형태로 인용된 구절을 자동으로 찾습니다")
    if upcoming:
        if not _chart(C.timeline_upcoming(upcoming), f"{key}_timeline"):
            _empty_card("시행 예정 개정이 없습니다", "공포 후 아직 시행 전인 개정이 확인되지 않았습니다", "🗓️")


# ------------------------------------------------------------------
# 공용 렌더링
# ------------------------------------------------------------------
def _styled(df: pd.DataFrame, status_col: str = "검사 결과"):
    if df.empty or status_col not in df.columns:
        return df
    try:
        from lawcheck.report import _bucket_of_label
        return df.style.apply(
            lambda row: [f"background-color: {STATUS_STYLE.get(_bucket_of_label(row[status_col]), STATUS_STYLE['notfound'])[0]};"
                         f" color: {STATUS_STYLE.get(_bucket_of_label(row[status_col]), STATUS_STYLE['notfound'])[1]}"
                         for _ in row],
            axis=1,
        )
    except Exception:
        return df


def render_metrics(checks: list, articles: list | None = None) -> None:
    if checks:
        counts: dict[str, int] = {}
        for c in checks:
            counts[c.status] = counts.get(c.status, 0) + 1
        cols = st.columns(4)
        cols[0].metric("검사 건수", f"{len(checks)}건")
        cols[1].metric("✅ 일치·보정", f"{counts.get('ok', 0) + counts.get('corrected', 0)}건")
        cols[2].metric("🟣🟠 약칭·제명변경", f"{counts.get('alias', 0) + counts.get('renamed', 0)}건")
        problem = (counts.get("mismatch", 0) + counts.get("abolished", 0)
                   + counts.get("notfound", 0) + counts.get("error", 0))
        cols[3].metric("⚠️ 조치 필요", f"{problem}건")
        st.markdown(U.status_pills(C.status_rows(checks)), unsafe_allow_html=True)
    if articles:
        a_problem = sum(1 for a in articles if a.is_problem)
        a_cols = st.columns(4)
        a_cols[0].metric("조문 검증", f"{len(articles)}건")
        a_cols[1].metric("✅ 조문 확인", f"{sum(1 for a in articles if a.status == 'ok')}건")
        a_cols[2].metric("🟠⛔ 변경·삭제", f"{sum(1 for a in articles if a.status in ('changed', 'deleted'))}건")
        a_cols[3].metric("⚠️ 조문 조치 필요", f"{a_problem}건")
        st.markdown(U.status_pills(C.article_rows(articles)), unsafe_allow_html=True)


def render_problem_details(checks: list, key: str) -> None:
    problems = [c for c in checks if c.needs_action]
    if not problems:
        st.success("모든 명칭이 현행 법령과 일치하거나 약칭·구분 보정으로 확인되었습니다.")
        return
    with st.expander(f"⚠️ 조치가 필요한 항목 {len(problems)}건 자세히 보기", expanded=len(problems) <= 5):
        for c in problems:
            head = f"{c.label} · {c.input_name}"
            st.markdown(f"**{head}**")
            lines = []
            if c.official_name:
                lines.append(f"- 검색된 정식명칭: **{c.official_name}**")
            if c.enforce_date:
                lines.append(f"- 최신 시행일자: {format_date(c.enforce_date)}")
            if c.change_type:
                lines.append(f"- 최근 제개정: {c.change_type}")
            if c.dept:
                lines.append(f"- 소관부처: {c.dept}")
            if c.note:
                lines.append(f"- 안내: {c.note}")
            if c.url:
                lines.append(f"- [국가법령정보센터 원문]({c.url})")
            st.markdown("\n".join(lines))
            st.markdown("---")


def render_name_results(checks: list, key: str, articles: list | None = None) -> pd.DataFrame:
    df = R.names_dataframe(checks)
    if df.empty:
        return df
    render_metrics(checks, articles)
    labels = [lab for lab in df["검사 결과"].unique().tolist() if lab]
    picked = st.multiselect("상태별로 보기", options=labels, default=labels, key=f"{key}_filter")
    view = df[df["검사 결과"].isin(picked)] if picked else df
    show_cols = ["입력 명칭", "검사 결과", "검색된 정식명칭", "최근 제개정", "최신 시행일자",
                 "시행 예정 개정", "소관부처", "문서 내 언급", "조치 안내", "공식 원문"]
    show_cols = [c for c in show_cols if c in view.columns]
    st.dataframe(
        _styled(view[show_cols], "검사 결과"),
        hide_index=True,
        column_config={
            "공식 원문": st.column_config.LinkColumn("공식 원문", display_text="원문 열기"),
            "조치 안내": st.column_config.TextColumn("조치 안내", width="large"),
        },
        **W,
    )
    render_problem_details(checks, key)
    return df


def render_article_results(checks: list, key: str) -> pd.DataFrame:
    df = R.articles_dataframe(checks)
    if df.empty:
        return df
    render_metrics([], checks)
    labels = [lab for lab in df["조문 검증 결과"].unique().tolist() if lab]
    picked = st.multiselect("조문 상태별로 보기", options=labels, default=labels, key=f"{key}_afilter")
    view = df[df["조문 검증 결과"].isin(picked)] if picked else df
    show_cols = ["법령명(문서)", "조문(문서)", "조문 검증 결과", "정식 법령명", "조문 제목",
                 "조문 시행일자", "항·호 확인", "안내", "공식 원문"]
    show_cols = [c for c in show_cols if c in view.columns]
    st.dataframe(
        _styled(view[show_cols], "조문 검증 결과"),
        hide_index=True,
        column_config={"공식 원문": st.column_config.LinkColumn("공식 원문", display_text="원문 열기")},
        **W,
    )
    with st.expander("조문 본문·문맥 자세히 보기"):
        for a in checks:
            st.markdown(f"**{a.label} · {a.law_input} {a.article_input}**")
            if a.article_no:
                st.caption(f"{a.official_name} {a.article_no} {a.title} · 시행 {format_date(a.effective_date)}"
                           + (f" · 변경표시 {a.changed}" if a.changed else ""))
            if a.hang_verified:
                st.caption(f"항·호 확인: {a.hang_verified}")
            if a.matched_text:
                st.markdown(
                    f"<div class='lc-note'><b>인용한 항·호</b><br>{a.matched_text}</div>",
                    unsafe_allow_html=True,
                )
            if a.text:
                st.text_area("조문 원문", a.text, height=140, disabled=True, key=f"{key}_ta_{id(a)}")
            if a.note:
                st.markdown(f"<div class='lc-note'>{a.note}</div>", unsafe_allow_html=True)
            if a.context:
                st.caption(f"문서 속 문맥: {a.context}")
            st.markdown("---")
    return df


def render_downloads(prefix: str, names: list, articles: list, source: str,
                     upcoming: list | None = None, system: dict | None = None,
                     diff: dict | None = None, citations: list | None = None) -> None:
    name_df = R.names_dataframe(names)
    article_df = R.articles_dataframe(articles)
    sheets = {"요약": R.summary_dataframe(R.summary_rows(names, articles, source))}
    if not name_df.empty:
        sheets["법령검토결과"] = name_df
    if not article_df.empty:
        sheets["조문검증"] = article_df
    if upcoming:
        sheets["시행예정개정"] = R.upcoming_dataframe(upcoming)
    if system and system.get("nodes"):
        sheets["법령체계"] = R.system_dataframe(system["nodes"])
    if diff and diff.get("changes"):
        sheets["신구조문비교"] = R.diff_dataframe(diff["changes"])

    stamp = now_kst().strftime("%Y%m%d")
    c1, c2, c3, c4 = st.columns(4)
    try:
        c1.download_button("📥 엑셀(다중 시트)", data=R.to_excel(sheets),
                           file_name=f"법령검사_{prefix}_{stamp}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           key=f"{prefix}_xlsx", **W)
    except Exception as e:  # pragma: no cover
        c1.error(f"엑셀 생성 실패: {e}")
    if not name_df.empty:
        c2.download_button("📥 CSV", data=R.to_csv(name_df),
                           file_name=f"법령검사_{prefix}_{stamp}.csv", mime="text/csv",
                           key=f"{prefix}_csv", **W)
    md = R.build_markdown(names, articles, source=source, upcoming=upcoming, system=system, diff=diff)
    c3.download_button("📄 Markdown 보고서", data=md.encode("utf-8"),
                       file_name=f"법령검사보고서_{prefix}_{stamp}.md", mime="text/markdown",
                       key=f"{prefix}_md", **W)
    c4.download_button("🖨️ HTML 보고서", data=R.build_html(names, articles, source=source,
                                                          upcoming=upcoming, system=system, diff=diff,
                                                          citations=citations).encode("utf-8"),
                       file_name=f"법령검사보고서_{prefix}_{stamp}.html", mime="text/html",
                       key=f"{prefix}_html", **W)
    with st.expander("JSON 원본 데이터"):
        payload = {
            "meta": R.report_meta(source),
            "names": [c.to_row() for c in names],
            "articles": [a.to_row() for a in articles],
        }
        st.download_button("📥 JSON 다운로드", data=R.to_json(payload),
                           file_name=f"법령검사_{prefix}_{stamp}.json", mime="application/json",
                           key=f"{prefix}_json")


def _progress():
    bar = st.progress(0.0, text="준비 중...")

    def update(done: int, total: int, message: str) -> None:
        bar.progress(min(done / max(total, 1), 1.0), text=message)

    def close() -> None:
        bar.empty()

    return update, close


# ------------------------------------------------------------------
# 사이드바
# ------------------------------------------------------------------
oc = _secret("LAW_API_OC")

with st.sidebar:
    st.header("⚙️ 설정")
    if oc:
        st.success("API 인증값(OC)이 설정되어 있습니다.")
    else:
        st.error("API 인증값(OC)이 없습니다.")
        with st.expander("설정 방법", expanded=True):
            st.markdown(
                "1. [open.law.go.kr](https://open.law.go.kr) → OPEN API 활용 신청\n"
                "2. Streamlit Cloud → 앱 → Settings → Secrets\n"
                "3. `LAW_API_OC = \"발급받은 값\"` 입력 후 저장(자동 재시작)\n"
                "4. 로컬 실행 시에는 `.streamlit/secrets.toml` 또는 환경변수 사용"
            )
    if st.button("🔌 API 연결 진단", key="diag_btn", disabled=not oc, **W):
        with st.spinner("인증 상태를 확인하는 중..."):
            st.session_state["diag"] = get_api(oc).diagnose()
    diag = st.session_state.get("diag")
    if diag:
        if diag.get("ok"):
            st.success(diag["message"])
        else:
            st.error(diag["message"])

    st.markdown("---")
    check_upcoming = st.checkbox("시행 예정(미시행) 개정 확인", value=True,
                                 help="공포됐지만 아직 시행 전인 개정을 법령마다 한 번 더 조회합니다(건당 1회 추가 호출).")
    max_workers = st.slider("동시 조회 수", 1, 4, 2,
                            help="한 번에 여러 법령을 병렬로 조회합니다. 429(호출 한도) 오류가 나면 1로 낮추세요.")
    verify_quote_articles = st.checkbox("문서 검사 시 인용 조문도 함께 검증", value=True)
    max_quote_articles = st.slider("자동 검증할 인용 조문 수", 5, 60, 25, step=5,
                                   help="조문 1건당 API를 1~2회 호출합니다.")

    st.markdown("---")
    if st.button("🧹 조회 캐시 비우기", key="clear_cache", **W):
        if oc:
            get_api(oc).http.clear_cache()
        st.info("캐시를 비웠습니다. 다음 조회는 새로 API를 호출합니다.")
    usage = get_api(oc).http.stats.as_dict() if oc else {"requests": 0, "cache_hits": 0, "failures": 0}
    st.caption(f"이번 세션 호출 {usage['requests']}회 · 캐시 적중 {usage['cache_hits']}회 · 실패 {usage['failures']}회")

    with st.expander("📚 내장 약칭·제명변경 사전"):
        st.caption("자주 쓰는 약칭과 제명이 바뀐 법령을 자동으로 정식명칭으로 바꿔 조회합니다. "
                   "`lawcheck/config.py`에서 항목을 추가할 수 있습니다.")
        st.dataframe(
            pd.DataFrame(
                [("약칭", k, v) for k, v in LAW_ALIASES.items()]
                + [("구 명칭", k, v[0]) for k, v in KNOWN_RENAMES.items()]
                + [("폐지·통합", k, v) for k, v in KNOWN_ABOLISHED.items()],
                columns=["구분", "입력 명칭", "조회 명칭/안내"],
            ),
            hide_index=True, **W,
        )
    st.markdown("---")
    st.caption(f"v{APP_VERSION} · 참고용 자동 점검이며 최종 확인은 law.go.kr 원문에서 하세요.")

api = get_api(oc)
ready = bool(oc)

st.title(f"📋 {APP_NAME}")
st.caption(
    "국가법령정보센터(law.go.kr) Open API로 **법령명·시행일자·조문·법령 체계**를 실시간 확인합니다. "
    f"문서 형식 {', '.join(SUPPORTED_EXTENSIONS)} 지원 · 색상은 조치 필요도(초록=정상, 빨강=확인 필요)를 뜻합니다."
)
if not ready:
    st.info("왼쪽 사이드바에서 **API 인증값(설정 방법)**을 확인해 주세요. 인증값 없이도 문서에서 법령명·조문을 추출하는 기능은 동작합니다.")

tabs = st.tabs([
    "🏠 시작/요약", "📄 문서 검사", "📈 대시보드", "🔗 인용 조문 검증", "🔎 법령 조회",
    "⚖️ 조문 조회", "🏛️ 법령 체계·신구 비교", "📊 엑셀 일괄", "❓ 도움말",
])
(tab_home, tab_doc, tab_dash, tab_cite, tab_law, tab_article, tab_system, tab_batch,
 tab_help) = tabs


# ------------------------------------------------------------------
# 탭: 시작/요약
# ------------------------------------------------------------------
with tab_home:
    st.subheader("무엇을 확인할까요?")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("#### 1. 제안요청서 파일")
        st.caption("한글·워드·PDF를 올리면 법령명과 조문 인용을 자동으로 찾아 검사합니다.")
        if st.button("문서 검사로 이동 →", key="go_doc", **W):
            st.session_state["_goto"] = "doc"
    with c2:
        st.markdown("#### 2. 법령명 한 건")
        st.caption("약칭·구 명칭·시행 예정 개정·폐지 여부를 바로 확인합니다.")
        if st.button("법령 조회로 이동 →", key="go_law", **W):
            st.session_state["_goto"] = "law"
    with c3:
        st.markdown("#### 3. 엑셀 목록")
        st.caption("법령명 목록을 한 번에 조회해 결과를 엑셀로 받습니다.")
        if st.button("엑셀 일괄로 이동 →", key="go_batch", **W):
            st.session_state["_goto"] = "batch"

    st.markdown("---")
    left, right = st.columns([3, 2])
    with left:
        st.markdown("#### 최근 검사 결과")
        last = st.session_state.get("last_run")
        if last:
            st.markdown(
                f"- 대상: **{last['source']}**\n"
                f"- 실행: {last['when']}\n"
                f"- 법령 {last['names']}건 중 조치 필요 **{last['problems']}건**"
                + (f", 인용 조문 {last['articles']}건 중 문제 **{last['article_problems']}건**" if last.get("articles") else "")
            )
            current = _latest_result()
            if current:
                st.markdown(kpi_html(current["names"], current["articles"],
                                     _upcoming_rows(current["names"])), unsafe_allow_html=True)
            if st.button("최근 결과 표 다시 열기", key="reopen", **W):
                st.session_state["_goto"] = "doc"
        else:
            st.caption("아직 검사 결과가 없습니다. 아래 '샘플로 확인'을 눌러 동작을 볼 수 있습니다.")
        if st.button("▶️ 샘플 법령 6건으로 확인", key="run_sample", disabled=not ready, type="primary", **W):
            update, close = _progress()
            checks = verify_names(api, [(n, None) for n in SAMPLE_LAWS],
                                  check_upcoming=check_upcoming, progress=update, max_workers=max_workers)
            close()
            st.session_state["sample_result"] = checks
            problems = sum(1 for c in checks if c.needs_action)
            st.session_state["last_run"] = {
                "source": "샘플(내장 목록)", "when": now_kst().strftime("%Y-%m-%d %H:%M"),
                "names": len(checks), "problems": problems, "articles": 0, "article_problems": 0,
            }
            st.rerun()
        sample = st.session_state.get("sample_result")
        if sample:
            render_name_results(sample, "sample")
    with right:
        st.markdown("#### 이 도구가 보는 것")
        st.markdown(
            "- **명칭**: 정식 명칭 일치·약칭·제명 변경·폐지 표시\n"
            "- **시점**: 공포일자·최신 시행일자·시행 예정 개정(D-day)\n"
            "- **조문**: 인용한 제N조 제N항 제N호의 실존 여부와 삭제·변경 표시\n"
            "- **체계**: 법률→시행령→시행규칙, 위임 조문, 직전 시행본과의 조문 비교\n"
            "- **산출**: 엑셀(다중 시트)·CSV·Markdown·HTML·JSON"
        )
        st.markdown("#### 주의")
        st.markdown(f"<div class='lc-note'>{DISCLAIMER}</div>", unsafe_allow_html=True)
        st.markdown("#### 색 범례")
        st.markdown(U.legend(), unsafe_allow_html=True)

    if st.session_state.get("_goto"):
        target = st.session_state.pop("_goto")
        tab_names = {"doc": "문서 검사", "law": "법령 조회", "batch": "엑셀 일괄"}
        st.info(f"상단의 '{tab_names.get(target, target)}' 탭을 눌러 이어서 진행하세요.")


# ------------------------------------------------------------------
# 탭: 문서 검사
# ------------------------------------------------------------------
with tab_doc:
    st.subheader("제안요청서 파일을 올리면 법령명과 조문 인용을 자동으로 찾아 검사합니다")
    st.caption("여러 파일을 한 번에 올릴 수 있습니다. 문서 안에서 법령명을 찾고, 국가법령정보센터 검색 결과와 대조합니다.")

    files = st.file_uploader(
        "제안요청서·과업지시서·계약서 파일",
        type=list(SUPPORTED_EXTENSIONS), accept_multiple_files=True, key="doc_files",
        help="한글(hwp/hwpx)·워드(docx)·텍스트 PDF·TXT/MD/HTML/CSV 지원. 이미지로만 된 스캔 PDF는 OCR이 필요합니다.",
    )
    with st.expander("📋 파일 없이 본문을 붙여넣어 검사하기"):
        pasted = st.text_area(
            "관련 법령 부분을 복사해 붙여넣으세요",
            height=160,
            placeholder="예:\n1. 「개인정보 보호법」 제29조\n2. 「전자정부법」 제45조\n3. 「정보통신망법」",
            key="pasted_text",
        )

    with st.expander("🧪 샘플 문서로 먼저 체험하기"):
        st.caption("가상의 제안요청서 발췌문으로 법령명·조문 추출과 검사 흐름을 미리 볼 수 있습니다.")
        c_sample, c_clear = st.columns(2)
        if c_sample.button("샘플 문서 불러오기", key="load_sample", **W):
            st.session_state["use_sample_doc"] = True
            st.rerun()
        if c_clear.button("샘플 해제", key="clear_sample", **W):
            st.session_state["use_sample_doc"] = False
            st.rerun()
        if st.session_state.get("use_sample_doc"):
            st.caption("지금은 **샘플 문서**를 함께 검사합니다.")

    docs = []
    if files:
        for f in files:
            docs.append(read_document(f.name, f.getvalue()))
    ok_docs = [d for d in docs if d.ok]
    if docs:
        st.markdown("#### 파일 읽기 결과")
        stats_df = pd.DataFrame(document_stats(docs))
        st.dataframe(stats_df, hide_index=True, **W)
        for d in docs:
            if d.error:
                st.error(f"**{d.name}** — {d.error}")

    parts, labels = [], []
    if ok_docs:
        parts.append(merge_documents(ok_docs))
        labels.append(", ".join(d.name for d in ok_docs)[:100])
    pasted_text = (pasted or "").strip()
    if pasted_text:
        parts.append(pasted_text)
        labels.append("붙여넣은 본문")
    sample_text = _sample_doc() if st.session_state.get("use_sample_doc") else ""
    if sample_text:
        parts.append(sample_text)
        labels.append("샘플 문서")
    merged = "\n\n".join(parts).strip()
    source_label = " + ".join(labels)

    if merged:
        st.session_state["doc_text"] = merged
        key = _doc_key(merged)
        st.session_state["doc_key"] = key
        guess = looks_like_proposal(merged)
        found_laws = extract_law_names(merged)
        citations = extract_citations(merged)
        annexes = extract_annex_refs(merged)

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("문서 글자 수", f"{len(merged):,}자")
        m2.metric("찾은 법령·지침", f"{len(found_laws)}건")
        m3.metric("찾은 조문 인용", f"{len(citations)}건")
        m4.metric("찾은 별표 인용", f"{len(annexes)}건")
        if guess:
            st.caption(f"문서 성격 추정: **{guess}**")

        if not found_laws:
            st.warning(
                "문서에서 법령명을 찾지 못했습니다. 「 」 표기 없이 문장 속에 섞여 있으면 인식이 어려울 수 있습니다. "
                "'법령 조회' 탭을 이용하거나, 관련 법령 부분만 붙여넣어 보세요."
            )
        else:
            st.markdown("#### 검사 대상 목록 (직접 고치세요)")
            edit_df = pd.DataFrame({
                "검사대상 법령·지침명": found_laws,
                "구분": [guess_gubun(n) for n in found_laws],
            })
            edited = st.data_editor(
                edit_df, num_rows="dynamic", hide_index=True,
                column_config={"구분": st.column_config.SelectboxColumn(
                    "구분", options=["법령", "행정규칙", "자치법규"], required=True)},
                key=f"law_editor_{key}", **W,
            )
            st.caption("잘못 추출된 항목은 지우거나 고칠 수 있고, 새 줄을 추가해 직접 넣을 수도 있습니다.")

            if st.button("🔍 전체 검사 시작", type="primary", disabled=not ready, key="run_doc", **W):
                items = [
                    (str(r["검사대상 법령·지침명"]).strip(), str(r.get("구분") or "법령"))
                    for r in edited.to_dict("records")
                    if str(r.get("검사대상 법령·지침명") or "").strip() not in ("", "nan")
                ]
                if not items:
                    st.warning("검사할 명칭이 없습니다.")
                else:
                    update, close = _progress()
                    checks = verify_names(api, items, text=merged, check_upcoming=check_upcoming,
                                          progress=update, max_workers=max_workers)
                    quote_checks = []
                    if verify_quote_articles and citations:
                        close()
                        st.info(f"인용 조문 {min(len(citations), max_quote_articles)}건도 함께 검증합니다.")
                        update2, close2 = _progress()
                        quote_checks = verify_articles(
                            api, citations[:max_quote_articles], progress=update2, max_workers=max_workers)
                        close2()
                    else:
                        close()
                    st.session_state["doc_result"] = {
                        "key": key, "source": source_label, "names": checks,
                        "articles": quote_checks, "citations": citations,
                        "when": now_kst().strftime("%Y-%m-%d %H:%M"),
                    }
                    st.session_state["last_run"] = {
                        "source": source_label, "when": now_kst().strftime("%Y-%m-%d %H:%M"),
                        "names": len(checks), "problems": sum(1 for c in checks if c.needs_action),
                        "articles": len(quote_checks),
                        "article_problems": sum(1 for a in quote_checks if a.is_problem),
                    }
                    st.rerun()

        result = st.session_state.get("doc_result")
        if result and result["key"] == key:
            up = _upcoming_rows(result["names"]) if result["names"] else None
            st.markdown(U.section("시각화 요약", "차트에 마우스를 올리면 상세 값이 보입니다"),
                        unsafe_allow_html=True)
            st.markdown(kpi_html(result["names"], result.get("articles"), up), unsafe_allow_html=True)
            render_visuals(result["names"], result.get("articles"), result.get("citations"),
                           up, key=f"doc_{key}")
            if result["names"]:
                st.markdown("### 검사 결과")
                render_name_results(result["names"], "doc")
            if result.get("articles"):
                st.markdown("### 인용 조문 검증 결과")
                render_article_results(result["articles"], "docart")
            render_downloads("문서", result["names"], result.get("articles") or [], result["source"],
                             upcoming=up, citations=result.get("citations"))
    else:
        st.session_state.pop("doc_text", None)
        st.info("파일을 올리거나 본문을 붙여넣으면 분석을 시작합니다.")


def render_drilldown(names: list) -> None:
    """대시보드의 항목별 드릴다운: 상태 필터·빠른 검색·표·조치 항목 상세."""
    st.markdown(U.section("항목별 드릴다운", "상태 필터·빠른 검색으로 좁힌 뒤 표에서 확인하세요"),
                unsafe_allow_html=True)
    df = R.names_dataframe(names)
    f1, f2 = st.columns([2, 3])
    with f1:
        query = st.text_input("빠른 검색 (법령명·안내·부처)", key="dash_q",
                              placeholder="예: 개인정보, 문체부")
    with f2:
        status_labels = [lab for lab in df["검사 결과"].unique().tolist() if lab]
        picked = st.multiselect("상태 필터", options=status_labels, default=status_labels,
                                key="dash_status")
    view = df[df["검사 결과"].isin(picked)] if picked else df
    if query.strip():
        needle = query.strip().lower()
        mask = view.apply(
            lambda row: needle in " ".join(str(v) for v in row.values).lower(), axis=1)
        view = view[mask]
    st.caption(f"{len(view)}건 표시 / 전체 {len(df)}건")
    show_cols = [c for c in DASH_COLUMNS if c in view.columns]
    st.dataframe(
        _styled(view[show_cols], "검사 결과"), hide_index=True,
        column_config={
            "공식 원문": st.column_config.LinkColumn("공식 원문", display_text="원문 열기"),
            "조치 안내": st.column_config.TextColumn("조치 안내", width="large"),
        },
        key="dash_table", **W,
    )

    problems = [c for c in names if c.needs_action]
    if problems:
        st.markdown(U.section("조치 필요 항목 상세", "항목을 고르면 근거·원문 링크를 모아 보여 줍니다"),
                    unsafe_allow_html=True)
        labels = [f"{c.label} · {c.input_name}" for c in problems]
        picked_label = st.selectbox("항목 선택", options=labels, key="dash_pick")
        chosen = problems[labels.index(picked_label)]
        st.markdown(f"**{chosen.label}** — {chosen.input_name}")
        detail = []
        if chosen.official_name:
            detail.append(f"- 검색된 정식명칭: **{chosen.official_name}**")
        if chosen.enforce_date:
            detail.append(f"- 최신 시행일자: {format_date(chosen.enforce_date)}")
        if chosen.change_type:
            detail.append(f"- 최근 제개정: {chosen.change_type}")
        if chosen.dept:
            detail.append(f"- 소관부처: {chosen.dept}")
        if chosen.note:
            detail.append(f"- 안내: {chosen.note}")
        if chosen.context:
            detail.append(f"- 문서 속 문맥: {truncate(chosen.context, 160)}")
        if detail:
            st.markdown("\n".join(detail))
        if chosen.upcoming:
            st.markdown(f"- 시행 예정 개정 {len(chosen.upcoming)}건")
            st.dataframe(R.upcoming_dataframe(chosen.upcoming, chosen.official_name),
                         hide_index=True, **W)
        if chosen.url:
            st.link_button("국가법령정보센터 원문 열기", chosen.url)
    else:
        st.success("조치가 필요한 항목이 없습니다.")


# ------------------------------------------------------------------
# 탭: 대시보드
# ------------------------------------------------------------------
DASH_COLUMNS = ["입력 명칭", "검사 결과", "검색된 정식명칭", "최근 제개정", "최신 시행일자",
                "시행 예정 개정", "소관부처", "문서 내 언급", "조치 안내", "공식 원문"]


with tab_dash:
    st.subheader("한눈에 보는 점검 대시보드")
    st.caption("가장 최근 검사 결과를 요약 카드·차트·관계망으로 보여 줍니다. 아래 표에서 항목을 골라 상세를 확인하세요.")
    latest = _latest_result()
    if not latest or not (latest["names"] or latest["articles"]):
        _empty_card("아직 검사 결과가 없습니다",
                    "'📄 문서 검사' 탭에서 파일을 올리거나, '🏠 시작/요약' 탭의 샘플 검사를 실행해 보세요.", "📈")
        g1, g2 = st.columns(2)
        g1.markdown("- 문서 다중 검사 → **📄 문서 검사**\n- 목록 일괄 조회 → **📊 엑셀 일괄**")
        g2.markdown("- 법령명 단건 확인 → **🔎 법령 조회**\n- 조문 인용 검증 → **🔗 인용 조문 검증**")
    else:
        names = latest["names"]
        articles = latest["articles"]
        citations = latest["citations"]
        up = _upcoming_rows(names)
        st.caption(f"대상: **{latest['source']}**"
                   + (f" · 실행 {latest['when']}" if latest["when"] else ""))
        st.markdown(kpi_html(names, articles, up), unsafe_allow_html=True)
        st.markdown(U.status_pills(C.status_rows(names)), unsafe_allow_html=True)

        st.markdown(U.section("분포와 순위", "도넛=상태 비율 · 오른쪽=문서 안 언급 순위"),
                    unsafe_allow_html=True)
        left, right = st.columns(2)
        with left:
            if not _chart(C.donut_status(names), "dash_donut"):
                _empty_card("상태 분포를 그릴 결과가 없습니다")
        with right:
            if not _chart(C.bar_mentions(names, top=12), "dash_mentions"):
                _empty_card("문서 내 언급 순위가 없습니다",
                            "파일을 올려 검사할 때 언급 횟수를 함께 셈니다", "📄")

        if citations:
            st.markdown(U.section("법령 → 조문 인용 지도",
                                  "면적이 큰 법령·조문을 더 많이 인용했습니다"),
                        unsafe_allow_html=True)
            if not _chart(C.treemap_citations(citations), "dash_tree"):
                _empty_card("인용 지도를 그릴 데이터가 없습니다")

        if articles or citations:
            left2, right2 = st.columns(2)
            with left2:
                if articles:
                    _chart(C.bar_articles(articles), "dash_art")
                else:
                    _empty_card("조문 검증 결과가 없습니다",
                                "'문서 검사'에서 인용 조문까지 검증하면 상태가 표시됩니다")
            with right2:
                if not _chart(C.citation_network(citations), "dash_net"):
                    _empty_card("인용 관계망이 없습니다", "「법령명」 제N조 인용을 찾으면 그려 줍니다", "🔗")

        if up:
            st.markdown(U.section("시행 예정 타임라인", "점 위 숫자는 오늘 기준 남은 일수(D-day)"),
                        unsafe_allow_html=True)
            _chart(C.timeline_upcoming(up), "dash_timeline")
            legend_rows = C.timeline_legend_rows(up)
            if legend_rows:
                st.markdown(U.legend(legend_rows), unsafe_allow_html=True)
        else:
            st.caption("확인된 시행 예정 개정은 없습니다(사이드바의 '시행 예정 개정 확인'이 켜져 있을 때 조회합니다).")

        if names:
            render_drilldown(names)


        if articles:
            with st.expander(f"🔗 인용 조문 상세 ({len(articles)}건)", expanded=False):
                article_labels = [f"{a.label} · {a.law_input} {a.article_input}" for a in articles]
                picked_article = st.selectbox("조문 선택", options=article_labels, key="dash_art_pick")
                art = articles[article_labels.index(picked_article)]
                st.markdown(f"**{art.label}** — {art.law_input} {art.article_input}")
                if art.article_no:
                    st.caption(f"{art.official_name} {art.article_no} {art.title} · 시행 "
                               f"{format_date(art.effective_date)}")
                if art.hang_verified:
                    st.caption(f"항·호 확인: {art.hang_verified}")
                if art.matched_text:
                    st.markdown(f"<div class='lc-note'><b>인용한 항·호</b><br>{art.matched_text}</div>",
                                unsafe_allow_html=True)
                if art.text:
                    st.text_area("조문 원문", art.text, height=140, disabled=True,
                                 key=f"dash_art_text_{article_labels.index(picked_article)}")
                if art.note:
                    st.markdown(U.note(art.note), unsafe_allow_html=True)
                if art.context:
                    st.caption(f"문서 속 문맥: {truncate(art.context, 160)}")
                if art.url:
                    st.link_button("국가법령정보센터 원문 열기", art.url)


# ------------------------------------------------------------------
# 탭: 인용 조문 검증
# ------------------------------------------------------------------
with tab_cite:
    st.subheader("문서에 인용된 조문이 실제로 존재하는지 확인합니다")
    st.caption("「법령명」 제N조 제N항 제N호 형태를 인식합니다. 항·호 번호까지 조문 구조와 대조합니다.")

    doc_text = st.session_state.get("doc_text", "")
    if doc_text:
        auto = extract_citations(doc_text)
        st.success(f"불러온 문서에서 인용 {len(auto)}건을 찾았습니다.")
    else:
        auto = []
        st.info("'문서 검사' 탭에서 문서를 올리면 자동으로 채워집니다. 아래에 직접 입력할 수도 있습니다.")

    with st.expander("✏️ 인용 직접 입력", expanded=not auto):
        manual = st.text_area(
            "한 줄에 하나씩 '법령명 | 조문' 형식",
            height=140, key="manual_cites",
            placeholder="개인정보 보호법 | 제29조\n전자정부법 | 제45조 제1항",
        )

    rows = [{"법령명": c["law"], "조문": c["label"], "문서 속 문맥": truncate(c["context"], 120)}
            for c in auto]
    for line in (manual or "").splitlines():
        if "|" in line:
            law, art = line.split("|", 1)
            if law.strip() and art.strip():
                rows.append({"법령명": law.strip(), "조문": art.strip(), "문서 속 문맥": "직접 입력"})

    if rows:
        quote_df = st.data_editor(pd.DataFrame(rows), num_rows="dynamic", hide_index=True,
                                  key="quote_editor", **W)
        limit = st.slider("검증할 최대 건수", 1, 80, min(max(len(rows), 1), 40), key="quote_limit",
                          help="건당 API 1~2회를 호출합니다.")
        if st.button("🔎 인용 조문 검증", type="primary", disabled=not ready, key="run_quote", **W):
            targets = [
                {"law": str(r["법령명"]).strip(), "article": str(r["조문"]).strip(),
                 "context": str(r.get("문서 속 문맥") or "")}
                for r in quote_df.to_dict("records")
                if str(r.get("법령명") or "").strip() not in ("", "nan")
                and str(r.get("조문") or "").strip() not in ("", "nan")
            ][:limit]
            if not targets:
                st.warning("검증할 인용이 없습니다.")
            else:
                update, close = _progress()
                checks = verify_articles(api, targets, progress=update, max_workers=max_workers)
                close()
                st.session_state["cite_result"] = checks
                st.session_state["last_run"] = {
                    "source": "인용 조문 직접 검증", "when": now_kst().strftime("%Y-%m-%d %H:%M"),
                    "names": 0, "problems": 0, "articles": len(checks),
                    "article_problems": sum(1 for c in checks if c.is_problem),
                }
                st.rerun()

        saved = st.session_state.get("cite_result")
        if saved:
            if not _chart(C.bar_articles(saved), "cite_bar"):
                _empty_card("조문 상태 차트를 그릴 결과가 없습니다")
            render_article_results(saved, "cite")
            render_downloads("인용조문", [], saved, "인용 조문 검증")
    else:
        st.caption("인용을 찾지 못했습니다. 「법령명」 제N조 형태로 문서에 적혀 있는지 확인해 보세요.")


# ------------------------------------------------------------------
# 탭: 법령 조회
# ------------------------------------------------------------------
with tab_law:
    st.subheader("법령명을 입력하면 정식 명칭·시행일·시행 예정 개정을 확인합니다")
    law_mode = st.radio("조회 방식", ["법령명으로 조회", "본문 키워드로 찾기"],
                        horizontal=True, key="law_mode",
                        help="'본문 키워드'는 특정 문구(예: 문화정보화 전담기관)가 조문에 들어 있는 법령을 찾습니다.")

    if law_mode == "본문 키워드로 찾기":
        st.caption("조문 본문에 해당 문구가 들어 있는 법령을 찾아 줍니다. 제안요청서의 근거 법령을 찾을 때 유용합니다.")
        kc1, kc2 = st.columns([3, 1])
        with kc1:
            keyword = st.text_input("키워드·문구", placeholder="예: 문화정보화 전담기관", key="body_keyword")
        with kc2:
            k_target = st.selectbox("검색 대상", ["법령", "행정규칙"], key="body_target")
        if st.button("🔎 본문에서 찾기", type="primary", disabled=not ready, key="run_body", **W):
            if not keyword.strip():
                st.warning("찾을 문구를 입력해 주세요.")
            else:
                with st.spinner("조문 본문을 검색하는 중..."):
                    try:
                        res = api.search_body_keyword(
                            keyword.strip(),
                            target="law" if k_target == "법령" else "admrul",
                            display=50)
                        st.session_state["body_result"] = {"keyword": keyword.strip(), "res": res}
                    except Exception as exc:
                        st.error(_err_text(exc))
        body_res = st.session_state.get("body_result")
        if body_res:
            res = body_res["res"]
            st.markdown(f"#### '{body_res['keyword']}' 본문 검색 결과")
            if res.error and not res.items:
                st.info(f"결과가 없습니다: {res.error}")
            else:
                st.caption(f"검색된 법령 {len(res.items)}건 (최대 50건 표시)")
                st.dataframe(pd.DataFrame([{
                    "법령명": i.get("name", ""),
                    "최근 제개정": i.get("change_type", ""),
                    "공포일자": format_date(i.get("proclaim_date")),
                    "시행일자": format_date(i.get("enforce_date")),
                    "소관부처": i.get("dept", ""),
                    "원문": i.get("url", ""),
                } for i in res.items]), hide_index=True,
                    column_config={"원문": st.column_config.LinkColumn("원문", display_text="열기")}, **W)
                st.caption("문구가 조문 본문에 있는지만 보여 줍니다. 실제 적용 여부·해석은 원문에서 확인하세요.")

    lc1, lc2 = st.columns([3, 1])
    with lc1:
        query_name = st.text_input("법령·지침명", placeholder="예: 개인정보 보호법 (약칭 가능: 국가계약법)",
                                   key="single_query")
    with lc2:
        gubun = st.selectbox("구분", ["법령", "행정규칙", "자치법규"], key="single_gubun")

    with st.expander("추가 조회 옵션"):
        opt_appendix = st.checkbox("별표·서식 목록", value=False)
        opt_delegated = st.checkbox("위임법령 목록", value=False)
        opt_history = st.checkbox("연혁(과거 시행본)", value=False)
        opt_ordin = st.checkbox("관련 자치법규(조례) 연계", value=False)

    if st.button("🔍 조회하기", type="primary", disabled=not ready, key="run_single", **W):
        if not query_name.strip():
            st.warning("법령·지침명을 입력해 주세요.")
        else:
            with st.spinner("국가법령정보센터에서 조회하는 중..."):
                result = check_name(api, query_name.strip(), gubun, check_upcoming=check_upcoming)
                extra = {}
                if result.official_name:
                    if result.law_id or result.mst:
                        if opt_appendix:
                            try:
                                extra["appendix"] = api.list_appendix(result.official_name)
                            except Exception as exc:
                                extra["appendix"] = {"items": [], "error": _err_text(exc)}
                        if opt_delegated:
                            try:
                                extra["delegated"] = api.get_delegated(mst=result.mst or None,
                                                                       law_id=result.law_id or None)
                            except Exception as exc:
                                extra["delegated"] = {"items": [], "error": _err_text(exc)}
                        if opt_ordin:
                            try:
                                extra["ordin"] = api.list_linked_ordinances(law_id=result.law_id or None,
                                                                            mst=result.mst or None)
                            except Exception as exc:
                                extra["ordin"] = {"items": [], "error": _err_text(exc)}
                    if opt_history:
                        extra["history"] = upcoming_changes(api, result.official_name)
                        try:
                            extra["history_all"] = api.search_history(result.official_name,
                                                                     lid=result.law_id or None)
                        except Exception as exc:
                            extra["history_all"] = None
                            extra["history_note"] = _err_text(exc)
            st.session_state["single_result"] = {"result": result, "extra": extra}

    saved_single = st.session_state.get("single_result")
    if saved_single:
        r = saved_single["result"]
        extra = saved_single["extra"]
        color = STATUS_STYLE.get(r.status, STATUS_STYLE["notfound"])
        st.markdown(
            f"<div style='background:{color[0]};color:{color[1]};padding:10px 14px;border-radius:8px;"
            f"font-weight:600;'>{r.label} — {r.note}</div>",
            unsafe_allow_html=True,
        )
        st.write("")
        if r.suggestions:
            st.caption("유사 검색 후보: " + " / ".join(r.suggestions))
        m = st.columns(4)
        m[0].metric("정식 명칭", r.official_name or "-")
        m[1].metric("공포일자", format_date(r.proclaim_date) or "-")
        m[2].metric("최신 시행일자", format_date(r.enforce_date) or "-")
        m[3].metric("소관부처", r.dept or "-")
        if r.change_type or r.law_type:
            st.caption(f"최근 제개정: {r.change_type or '-'} · 구분: {r.law_type or r.gubun}")
        if r.upcoming:
            st.warning(f"시행 예정 개정 {len(r.upcoming)}건이 있습니다.")
            st.dataframe(R.upcoming_dataframe(r.upcoming, r.official_name), hide_index=True, **W)
            _chart(C.timeline_upcoming([dict(u, name=r.official_name) for u in r.upcoming],
                                       title="시행 예정 개정 타임라인 (D-day)"),
                   "law_timeline")
        elif check_upcoming and r.official_name:
            st.caption("확인된 시행 예정 개정은 없습니다.")
        if r.url:
            st.link_button("국가법령정보센터 원문 열기", r.url)
        render_downloads("단건", [r], [], r.official_name or r.input_name, upcoming=r.upcoming)

        if extra.get("appendix"):
            st.markdown("#### 별표·서식")
            items = extra["appendix"].get("items") or []
            if items:
                st.dataframe(pd.DataFrame([{**i["fields"]} for i in items]), hide_index=True, **W)
            else:
                st.caption(extra["appendix"].get("error") or "별표·서식 목록이 없습니다.")
        if extra.get("delegated"):
            st.markdown("#### 위임법령")
            items = extra["delegated"].get("items") or []
            if items:
                st.dataframe(pd.DataFrame([{**i["fields"]} for i in items]), hide_index=True, **W)
            else:
                st.caption(extra["delegated"].get("error") or "위임법령 목록이 없거나 구조를 해석하지 못했습니다.")
        if extra.get("ordin"):
            st.markdown("#### 관련 자치법규")
            items = extra["ordin"].get("items") or []
            if items:
                st.dataframe(pd.DataFrame([{**i["fields"]} for i in items]), hide_index=True, **W)
            else:
                st.caption(extra["ordin"].get("error") or "연계 자치법규가 없거나 구조를 해석하지 못했습니다.")
        if extra.get("history_all"):
            st.markdown("#### 연혁(시행일별)")
            items = extra["history_all"].items
            if items:
                st.dataframe(pd.DataFrame([{
                    "법령명": i.get("name", ""),
                    "시행일자": format_date(i.get("enforce_date")),
                    "공포일자": format_date(i.get("proclaim_date")),
                    "제개정구분": i.get("change_type", ""),
                    "현행연혁": i.get("history_code", ""),
                    "법령일련번호": i.get("mst", ""),
                } for i in items]), hide_index=True, **W)
            else:
                st.caption(extra["history_all"].error or "연혁이 없습니다.")


# ------------------------------------------------------------------
# 탭: 조문 조회
# ------------------------------------------------------------------
with tab_article:
    st.subheader("법령의 특정 조문을 조회합니다(항·호·목 구조 포함)")
    st.caption("조문 본문과 조문별 시행일·변경 표시를 보여주고, 삭제 여부를 판단합니다. 과거 기준일 판정은 하지 않습니다.")
    ac1, ac2 = st.columns([3, 1])
    with ac1:
        a_law = st.text_input("법령명", placeholder="예: 개인정보 보호법", key="article_law")
    with ac2:
        a_no = st.text_input("조문 번호", placeholder="예: 제29조 또는 제10조의2", key="article_no")

    if st.button("🔎 조문 조회", type="primary", disabled=not ready, key="run_article", **W):
        if not a_law.strip() or not a_no.strip():
            st.warning("법령명과 조문 번호를 모두 입력해 주세요.")
        else:
            try:
                with st.spinner("조문을 조회하는 중..."):
                    check = check_article(api, a_law.strip(), a_no.strip())
                    history = None
                    if check.law_id:
                        try:
                            history = api.list_article_history(check.law_id, jo=None)
                        except Exception:
                            history = None
                st.session_state["article_result"] = {"check": check, "history": history}
            except Exception as exc:
                st.error(f"조문 조회 중 오류가 발생했습니다: {_err_text(exc)}")

    saved_article = st.session_state.get("article_result")
    if saved_article:
        c = saved_article["check"]
        color = STATUS_STYLE.get("ok" if c.status == "ok" else "mismatch", STATUS_STYLE["notfound"])
        if c.status == "ok":
            st.success(f"{c.label} — {c.note}")
        else:
            st.markdown(
                f"<div style='background:{color[0]};color:{color[1]};padding:10px 14px;border-radius:8px;"
                f"font-weight:600;'>{c.label} — {c.note}</div>", unsafe_allow_html=True)
        st.markdown(f"**법령:** {c.official_name or c.law_input}")
        st.markdown(f"**조문:** {c.article_no} {c.title}")
        mm = st.columns(3)
        mm[0].metric("조문 시행일자", format_date(c.effective_date) or "정보 없음")
        mm[1].metric("조문 변경 표시", c.changed or "정보 없음")
        mm[2].metric("항·호 확인", c.hang_verified or "-")
        st.text_area("조회된 조문", c.text or "조문 본문을 받지 못했습니다. 공식 원문을 확인하세요.",
                     height=260, disabled=True, key="article_text_out")
        if c.url:
            st.link_button("국가법령정보센터 원문 열기", c.url)
        st.caption("이 기능은 현행 조문 조회입니다. 과거 기준일의 적용 조문, 개정 전후 비교, 부칙 경과조치 판단은 하지 않습니다.")
        if saved_article["history"]:
            items = saved_article["history"].get("items") or []
            if items:
                st.markdown("#### 이 법령의 조문 개정 이력")
                st.dataframe(pd.DataFrame([{**i["fields"]} for i in items[:60]]), hide_index=True, **W)


# ------------------------------------------------------------------
# 탭: 법령 체계·신구 비교
# ------------------------------------------------------------------
with tab_system:
    st.subheader("법령 체계(법률 → 시행령 → 시행규칙)와 신구 조문을 확인합니다")
    s_law = st.text_input("법령명", placeholder="예: 개인정보 보호법", key="sys_law")
    sc1, sc2, sc3 = st.columns(3)
    with sc1:
        if st.button("🏛️ 법령 체계 확인", type="primary", disabled=not ready, key="run_system", **W):
            if not s_law.strip():
                st.warning("법령명을 입력해 주세요.")
            else:
                try:
                    with st.spinner("상위법·하위법령과 위임조문을 조회하는 중..."):
                        st.session_state["sys_result"] = law_system(api, s_law.strip())
                except Exception as exc:
                    st.error(f"법령 체계 조회 중 오류: {_err_text(exc)}")
    with sc2:
        if st.button("🔀 직전 시행본과 조문 비교", disabled=not ready, key="run_diff", **W):
            if not s_law.strip():
                st.warning("법령명을 입력해 주세요.")
            else:
                try:
                    with st.spinner("현행본과 직전 시행본을 비교하는 중..."):
                        st.session_state["diff_result"] = diff_versions(api, s_law.strip())
                except Exception as exc:
                    st.error(f"신구 비교 중 오류: {_err_text(exc)}")
    with sc3:
        if st.button("📑 법제처 신구법 대조표", disabled=not ready, key="run_oldnew", **W):
            if not s_law.strip():
                st.warning("법령명을 입력해 주세요.")
            else:
                try:
                    with st.spinner("법제처 신구법 대조표를 조회하는 중..."):
                        st.session_state["oldnew_result"] = old_new_table(api, s_law.strip())
                except Exception as exc:
                    st.error(f"신구법 대조표 조회 중 오류: {_err_text(exc)}")

    sys_res = st.session_state.get("sys_result")
    if sys_res:
        if sys_res.get("error"):
            st.error(sys_res["error"])
        else:
            st.markdown("#### 3단 체계")
            st.dataframe(R.system_dataframe(sys_res["nodes"]), hide_index=True, **W)
            if not _chart(C.system_graph(sys_res, title="법령 체계 관계망"), "sys_graph"):
                _empty_card("관계망을 그릴 수 없습니다", "법률·시행령·시행규칙 이름을 확인하지 못했습니다", "🏛️")
            else:
                st.caption("초록=확인, 노랑=검색 안 됨, 빨강=오류. 점선은 하위법령을 찾지 못한 연결입니다.")
            for note in sys_res.get("notes") or []:
                st.caption(f"· {note}")
            if sys_res.get("delegation"):
                st.markdown("#### 위임조문 3단비교 (법제처)")
                st.dataframe(R.delegation_dataframe(sys_res["delegation"]), hide_index=True, **W)
            elif sys_res.get("delegation_hint"):
                st.markdown("#### 위임 표현이 있는 조문 (3단비교 자료 없음)")
                st.dataframe(pd.DataFrame(sys_res["delegation_hint"]), hide_index=True, **W)
            if sys_res.get("delegated_laws"):
                st.markdown("#### 위임법령 목록")
                st.dataframe(pd.DataFrame([{**i["fields"]} for i in sys_res["delegated_laws"]]),
                             hide_index=True, **W)
            render_downloads("체계", [], [], sys_res["base"]["name"] if sys_res.get("base") else s_law,
                             system=sys_res)

    diff_res = st.session_state.get("diff_result")
    if diff_res:
        if diff_res.get("error"):
            st.error(diff_res["error"])
        else:
            st.markdown("#### 신구 조문 비교")
            counts = diff_res.get("counts") or {}
            dm = st.columns(4)
            dm[0].metric("비교 조문", f"{counts.get('비교조문', 0)}건")
            dm[1].metric("변경", f"{counts.get('변경', 0)}건")
            dm[2].metric("신설", f"{counts.get('신설', 0)}건")
            dm[3].metric("삭제", f"{counts.get('삭제', 0)}건")
            cur_meta = diff_res.get("current") or {}
            prev_meta = diff_res.get("previous") or {}
            st.caption(
                f"현행(시행 {format_date(cur_meta.get('enforce_date'))}, 조문 {cur_meta.get('article_count', '-')}개) "
                f"↔ 직전(시행 {format_date(prev_meta.get('enforce_date'))}, 조문 {prev_meta.get('article_count', '-')}개)"
            )
            if diff_res.get("note"):
                st.info(diff_res["note"])
            if diff_res.get("changes"):
                st.dataframe(R.diff_dataframe(diff_res["changes"]), hide_index=True, **W)
                st.markdown(U.section("신구 조문 시각 비교",
                                      "추가=초록, 삭제=빨강 취소선, 변경=단어 단위 하이라이트"),
                            unsafe_allow_html=True)
                st.markdown(U.diff_cards(diff_res["changes"], limit=30), unsafe_allow_html=True)
            render_downloads("신구비교", [], [], s_law, diff=diff_res)

    oldnew_res = st.session_state.get("oldnew_result")
    if oldnew_res:
        st.markdown("#### 법제처 신구법 대조표")
        if oldnew_res.get("error"):
            st.warning(oldnew_res["error"])
            if oldnew_res.get("raw_text"):
                with st.expander("응답 원문"):
                    st.text(oldnew_res["raw_text"][:4000])
        else:
            pairs = oldnew_res.get("pairs") or []
            st.caption(f"{oldnew_res.get('official_name', s_law)} · 조문 {len(pairs)}건이 달라졌습니다.")
            st.dataframe(pd.DataFrame([{"조문": p.get("no", ""), "구(이전)": p.get("old", ""),
                                        "신(현재)": p.get("new", "")} for p in pairs]),
                         hide_index=True, **W)
            if pairs:
                st.markdown(U.section("신구법 대조표 시각 비교",
                                      "추가=초록, 삭제=빨강, 변경=단어 단위 하이라이트"),
                            unsafe_allow_html=True)
                st.markdown(U.diff_cards([
                    {"조문": p.get("no", ""), "구분": "변경",
                     "이전": p.get("old", ""), "현행": p.get("new", "")} for p in pairs
                ], limit=20), unsafe_allow_html=True)


# ------------------------------------------------------------------
# 탭: 엑셀 일괄
# ------------------------------------------------------------------
with tab_batch:
    st.subheader("법령명 목록을 한 번에 조회합니다")
    st.caption("'법령명' 컬럼이 있는 엑셀(.xlsx) 또는 CSV를 올리세요. '구분' 컬럼이 있으면 함께 사용합니다.")
    sample_df = pd.DataFrame({
        "구분": ["법령", "법령", "행정규칙", "법령"],
        "법령명": ["개인정보 보호법", "전자정부법",
                  "지방자치단체를 당사자로 하는 계약에 관한 법률 시행령", "정보통신망법"],
    })
    st.download_button("📥 샘플 엑셀 양식", data=R.to_excel({"법령목록": sample_df}),
                       file_name="법령목록_샘플.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       key="sample_xlsx")

    up = st.file_uploader("엑셀 또는 CSV 파일", type=["xlsx", "csv"], key="batch_file")
    if up is not None:
        frame = None
        try:
            if up.name.lower().endswith(".csv"):
                try:
                    frame = pd.read_csv(up)
                except UnicodeDecodeError:
                    up.seek(0)
                    frame = pd.read_csv(up, encoding="cp949")
            else:
                frame = pd.read_excel(up)
        except Exception as e:
            st.error(f"파일을 읽지 못했습니다: {e}")

        if frame is not None:
            name_col = next((c for c in ("법령명", "법령·지침명", "법령지침명", "명칭") if c in frame.columns), None)
            gubun_col = "구분" if "구분" in frame.columns else None
            if not name_col:
                st.error("'법령명' 컬럼을 찾을 수 없습니다. 샘플 양식을 참고해 주세요.")
            else:
                st.dataframe(frame.head(30), hide_index=True, **W)
                if st.button("🔍 전체 일괄 조회", type="primary", disabled=not ready, key="run_batch", **W):
                    items = []
                    for row in frame.to_dict("records"):
                        name = str(row.get(name_col, "")).strip()
                        if not name or name == "nan":
                            continue
                        g = str(row.get(gubun_col, "") or "").strip() if gubun_col else ""
                        items.append((name, g or guess_gubun(name)))
                    if not items:
                        st.warning("조회할 법령명이 없습니다.")
                    else:
                        update, close = _progress()
                        checks = verify_names(api, items, check_upcoming=check_upcoming,
                                              progress=update, max_workers=max_workers)
                        close()
                        st.session_state["batch_result"] = {
                            "key": f"{up.name}:{up.size}", "source": up.name, "names": checks, "articles": [],
                        }
                        st.session_state["last_run"] = {
                            "source": up.name, "when": now_kst().strftime("%Y-%m-%d %H:%M"),
                            "names": len(checks), "problems": sum(1 for c in checks if c.needs_action),
                            "articles": 0, "article_problems": 0,
                        }
                        st.rerun()
                saved_batch = st.session_state.get("batch_result")
                if saved_batch and saved_batch["key"] == f"{up.name}:{up.size}":
                    render_name_results(saved_batch["names"], "batch")
                    up_items = [u for c in saved_batch["names"] for u in c.upcoming]
                    render_downloads("일괄", saved_batch["names"], [], saved_batch["source"], upcoming=up_items)


# ------------------------------------------------------------------
# 탭: 도움말
# ------------------------------------------------------------------
with tab_help:
    st.subheader("도움말 · 지원 범위 · 변경 이력")
    h1, h2 = st.columns(2)
    with h1:
        st.markdown("#### 검사 결과 색상")
        st.markdown(
            "- ✅ **명칭 일치** — 정식 명칭과 같습니다.\n"
            "- 🔵 **구분 보정** — 법령/행정규칙/자치법규 구분을 잘못 넣어도 자동으로 찾아냅니다.\n"
            "- 🟣 **약칭 사용** — '정보통신망법' 같은 약칭입니다. 제안서에는 정식명칭 표기를 권장합니다.\n"
            "- 🟠 **제명 변경** — 구 명칭입니다. 현행 명칭으로 고쳐 쓰세요.\n"
            "- ❗ **명칭 불일치** — 비슷하지만 다른 법령이 검색되었습니다.\n"
            "- ⛔ **폐지 표시** — 폐지·삭제 데이터로 확인되었습니다. 대체 법령을 확인하세요.\n"
            "- ⚠️ **검색결과 없음/오류** — 폐지로 단정하지 말고 원문에서 확인하세요."
        )
        st.markdown("#### 지원 문서 형식")
        st.markdown(
            "- 한글: **hwp**(5.x), **hwpx** — 표·글상자 문구까지 수집, 배포용 문서는 미리보기 본문 사용\n"
            "- 워드: **docx** — 본문·표·머리말/꼬리말·글상자\n"
            "- **pdf** — 텍스트 PDF만(스캔 이미지는 OCR 필요)\n"
            "- 텍스트: **txt / md / html / csv / xml** — 인코딩 자동 판별(UTF-8·CP949·UTF-16)"
        )
        st.markdown("#### 자주 묻는 질문")
        with st.expander("검색 결과가 없는데 폐지된 건가요?"):
            st.write("아닙니다. 명칭이 조금 다르거나, 행정규칙·자치법규일 수 있습니다. "
                     "시스템은 '삭제 데이터' 목록까지 확인하지만, 판단은 공식 원문에서 해 주세요.")
        with st.expander("왜 어떤 조문은 '항 불일치'로 나오나요?"):
            st.write("인용한 항·호 번호가 현행 조문 구조에 없을 때입니다. 개정으로 항이 통합·삭제되었을 수 있습니다. "
                     "조문 본문을 열어 실제 구조를 확인하세요.")
        with st.expander("API 호출 한도(429)에 걸리면?"):
            st.write("사이드바의 '동시 조회 수'를 1로 낮추고 잠시 후 다시 시도하세요. 조회 결과는 1시간 캐시되어 반복 호출을 줄입니다.")
        with st.expander("시행 예정 개정이 '없음'인데 실제로는 있나요?"):
            st.write("법령마다 1회 추가 조회하며, 호출이 실패하면 '확인 안 함'으로 표시됩니다. 민감한 법령은 원문에서 재확인하세요.")
    with h2:
        st.markdown("#### 데이터 출처")
        st.markdown(
            "- 국가법령정보센터 Open API (법제처): 법령·행정규칙·자치법규 검색, 본문, 조문(조항호목), "
            "3단비교(위임조문), 신구법, 별표·서식, 연혁, 약칭, 삭제 데이터\n"
            "- 인증값 발급: [open.law.go.kr](https://open.law.go.kr)\n"
            "- 원문 확인: [law.go.kr](https://www.law.go.kr)"
        )
        st.markdown("#### 참고한 오픈소스")
        st.markdown(
            "- `chrisryugj/korean-law-mcp` — 법제처 API 42종 사용법, eflaw `nw` 필터, HTML/빈 응답 방어, "
            "조문 인용 검증(verify_citations) 설계\n"
            "- `ChangooLee/mcp-kr-legislation` — target 카탈로그(lawjosub·lsDelegated·lsAbrv·datDel 등)\n"
            "- `legalize-kr/legalize-pipeline` — 법령 수집·정규화 파이프라인 구조\n"
            "- `arnaudmiribel/streamlit-extras` — 카드형 KPI·상태 배지(pill) UI 패턴\n"
            "- `plotly/dash-sample-apps`·`plotly/plotly.py` — 대시보드 카드 배치, 트리맵·타임라인 차트\n"
            "- `WestHealth/pyvis` — 네트워크 그래프 노드·엣지 표현(물리엔진 없이 Plotly 좌표 계산으로 구현)\n"
            "- `google/diff-match-patch`·`rtfpessoa/diff2html` — 단어 단위 diff와 추가(초록)/삭제(빨강) 표기\n"
            "- `PablocFonseca/streamlit-aggrid` — 표 빠른 필터·검색 UX\n"
            "- `python-docx`, `pypdf`, `olefile`, `openpyxl`, `pandas`, `Streamlit` — 문서 파싱·표시\n"
            "- HWP/HWPX 파서는 표준 라이브러리로 직접 구현"
        )
        st.markdown("#### 변경 이력")
        st.markdown(
            f"**v{APP_VERSION}** (2026-12-15)\n"
            "- 시각화 모듈(`lawcheck/charts.py`)·UI 모듈(`lawcheck/ui.py`) 신설\n"
            "- 상태 분포 도넛·막대, 문서 내 언급 순위, 법령→조문 인용 트리맵, 시행예정 D-day 타임라인\n"
            "- 법률→시행령→시행규칙 관계망, 문서→법령→조문 인용 관계망(Plotly 좌표 계산)\n"
            "- 신구법 단어 단위 Diff 뷰어(추가 초록·삭제 빨강)\n"
            "- 대시보드 탭·KPI 카드·상태 배지·빈 상태 안내 카드, 빠른 검색·상태 필터·항목 드릴다운\n"
            "- HTML 보고서에 KPI 카드·상태 분포·인용 순위·Diff 반영\n"
            "\n"
            "**v3.0.0** (2026-12-15)\n"
            "- 조문 항·호·목 단위 인용 검증, 삭제 조문 판별\n"
            "- 법령 체계(3단·위임조문), 신구 조문 비교, 시행 예정 목록(D-day)\n"
            "- 별표·서식·위임법령·연혁·관련 조례 조회\n"
            "- 다중 파일·붙여넣기 동시 지원, 파일별 추출 결과 표시\n"
            "- 엑셀 다중 시트(요약·법령·조문·시행예정·체계·신구비교), Markdown·HTML·JSON 보고서\n"
            "- 재시도·레이트리밋·캐시(메모리+디스크), 오류 원인별 안내\n"
            "\n"
            "**v2.x** — 조문 일괄 검증, 약칭/제명 변경, PDF 지원, 엑셀 3시트, UI 대비 개선"
        )
    st.markdown("---")
    st.markdown(f"<div class='lc-note'>{DISCLAIMER}</div>", unsafe_allow_html=True)
    st.caption(f"{APP_NAME} · v{APP_VERSION} · © gmyang4u (fork of catharina89/law-check-tool)")
