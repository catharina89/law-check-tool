# -*- coding: utf-8 -*-
"""
제안요청서 법령·지침 최신화 체크 도구 (웹 버전)
=================================================
국가법령정보센터(law.go.kr) Open API를 실시간으로 호출해서
입력한 법령/지침명이 현재 시행 중인 정식 명칭·최신 시행일자와
일치하는지 웹에서 바로 확인할 수 있는 도구입니다.

로컬 실행: streamlit run app.py
배포: Streamlit Community Cloud에 이 저장소를 연결하면 자동 배포됩니다.
"""
import hashlib
import io
import os
import re
import difflib
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

import pandas as pd
import streamlit as st

from law_utils import (
    bucket_of, build_summary_df, classify, classify_article, csv_safe,
    excel_bytes_multi, extract_article_refs, extract_law_article_pairs,
    extract_law_names, format_date, mention_info, normalize_name,
    pick_upcoming, resolve_alias_or_rename, row_style, today_kst,
    LAW_ALIASES, KNOWN_RENAMES, STATUS_STYLE,
)
# ------------------------------------------------------------------
# 기본 설정
# ------------------------------------------------------------------
st.set_page_config(
    page_title="제안요청서 법령·지침 최신화 체크 도구",
    page_icon="📋",
    layout="wide",
)

# 결과표의 글자색·배경색을 명시해 라이트/다크 테마 모두에서 가독성을 확보합니다.
st.markdown("""
<style>
[data-testid="stDataFrame"] { color: #202124 !important; }
[data-testid="stDataFrame"] div[role="gridcell"] {
    color: #202124 !important;
}
[data-testid="stDataFrame"] a { color: #075985 !important; }
</style>
""", unsafe_allow_html=True)

SEARCH_URL = "https://www.law.go.kr/DRF/lawSearch.do"

TARGET_MAP = {
    "법령": "law",
    "행정규칙": "admrul",
    "자치법규": "ordin",
}
GUBUN_LABELS = {"law": "법령", "admrul": "행정규칙", "ordin": "자치법규"}


# ------------------------------------------------------------------
# 국가법령정보센터 API 호출 & 파싱 (기존 check_laws.py 로직 재사용)
# ------------------------------------------------------------------
def http_get(url, params, retries=2, timeout=8):
    query = urllib.parse.urlencode(params, encoding="utf-8")
    full_url = f"{url}?{query}"
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(full_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last_err = e
            time.sleep(0.8 * attempt)
    raise RuntimeError(f"API 호출 실패: {last_err}") from last_err


def find_first_text(elem, candidate_tags):
    for tag in candidate_tags:
        found = elem.find(f".//{tag}")
        if found is not None and found.text:
            return found.text.strip()
    return None


def parse_search_result(xml_bytes):
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        return {"error": f"XML 파싱 실패: {e}"}

    total_count = find_first_text(root, ["totalCnt"])
    if total_count is not None and total_count.strip() == "0":
        return {"error": "검색결과 없음"}

    items = []
    for item in root.iter():
        local_name = item.tag.split("}")[-1].lower()
        if local_name not in {"law", "admrul", "ordin"}:
            continue
        name = find_first_text(item, ["법령명한글", "행정규칙명", "자치법규명", "법령명"])
        if name:
            items.append({
                "name": name,
                "law_id": find_first_text(item, ["법령ID", "법령id"]),
                "mst": find_first_text(item, ["법령일련번호", "법령키"]),
                "abbr": find_first_text(item, ["법령약칭명"]),
                "change_type": find_first_text(item, ["제개정구분명"]),
                "proclaim_date": find_first_text(item, ["공포일자"]),
                "enforce_date": find_first_text(item, ["시행일자"]),
                "dept": find_first_text(item, ["소관부처명", "소관부처"]),
                "url": find_first_text(item, ["법령상세링크", "행정규칙상세링크", "자치법규상세링크"]),
            })
    if not items:
        return {"error": "검색결과가 없거나 응답 구조를 해석하지 못함"}
    return {**items[0], "candidates": items, "error": None}


def excel_bytes(dataframe):
    """검토 결과를 엑셀 파일로 변환합니다."""
    return excel_bytes_multi({"법령검토결과": dataframe})


def read_document_text(uploaded_file):
    """
    업로드된 파일에서 텍스트를 추출한다.
    hwp / hwpx / docx / txt 를 지원하며, 실패 시 (None, 오류메시지)를 반환한다.
    """
    name = uploaded_file.name.lower()
    raw_bytes = uploaded_file.read()

    if name.endswith(".txt"):
        for enc in ("utf-8", "cp949", "utf-8-sig"):
            try:
                return raw_bytes.decode(enc), None
            except UnicodeDecodeError:
                continue
        return None, "텍스트 파일 인코딩을 인식하지 못했습니다."

    if name.endswith(".docx"):
        try:
            import docx  # python-docx
            doc = docx.Document(io.BytesIO(raw_bytes))
            parts = [p.text for p in doc.paragraphs]
            # 표 안의 텍스트도 수집 (법령 목록이 표에 들어있는 경우가 많음)
            for table in doc.tables:
                for row in table.rows:
                    for cell in row.cells:
                        parts.append(cell.text)
            return "\n".join(parts), None
        except Exception as e:
            return None, f"docx 파일을 읽지 못했습니다: {e}"

    if name.endswith(".pdf"):
        try:
            from pypdf import PdfReader
            pdf = PdfReader(io.BytesIO(raw_bytes))
            extracted = "\n".join(page.extract_text() or "" for page in pdf.pages).strip()
            if not extracted:
                return None, "PDF에서 텍스트를 추출하지 못했습니다. 이미지 스캔 PDF는 현재 지원하지 않습니다."
            return extracted, None
        except Exception as e:
            return None, f"PDF 파일을 읽지 못했습니다: {e}"

    if name.endswith(".hwpx") or name.endswith(".hwp"):
        from hwp_reader import extract_text_auto
        text, err = extract_text_auto(raw_bytes, uploaded_file.name)
        if err:
            return None, (
                f"{err}\n\n"
                "문서보안(DRM)이 적용된 파일이거나 형식이 특이한 경우일 수 있습니다. "
                "한글에서 '다른 이름으로 저장'으로 hwpx 또는 docx로 저장해 다시 올려보시거나, "
                "아래 '본문을 붙여넣어 검사하기'를 이용해주세요."
            )
        return text, None

    return None, "지원하지 않는 파일 형식입니다. (hwp, hwpx, docx, txt만 가능)"


def _search_one_target(oc, target, query_name):
    params = {"OC": oc, "target": target, "type": "XML", "query": query_name, "display": 30}
    try:
        raw = http_get(SEARCH_URL, params)
    except Exception as e:
        return {"error": f"네트워크 오류: {e}"}
    return parse_search_result(raw)


def check_one(oc, gubun, query_name):
    """지정 구분으로 우선 검색, 불일치/실패 시 다른 구분으로 자동 재시도."""
    primary_target = TARGET_MAP.get(gubun, "law")
    primary_result = _search_one_target(oc, primary_target, query_name)
    def exact_candidate(result):
        for candidate in result.get("candidates", []):
            if normalize_name(candidate.get("name")) == normalize_name(query_name):
                return candidate
        if result.get("name") and normalize_name(result["name"]) == normalize_name(query_name):
            return result
        return None

    exact = exact_candidate(primary_result)
    if exact:
        return {**primary_result, **exact, "matched_target": primary_target}

    searched = [(primary_target, primary_result)]
    other_targets = [t for t in ("law", "admrul", "ordin") if t != primary_target]
    for alt_target in other_targets:
        alt_result = _search_one_target(oc, alt_target, query_name)
        searched.append((alt_target, alt_result))
        exact = exact_candidate(alt_result)
        if exact:
            return {
                **alt_result, **exact, "matched_target": alt_target,
                "auto_corrected_from": GUBUN_LABELS.get(primary_target, primary_target),
                "auto_corrected_to": GUBUN_LABELS.get(alt_target, alt_target),
            }

    # 정식명칭으로는 일치하지 않지만 법령 약칭(예: 국가계약법)과 일치하는 경우
    for target, res in searched:
        for candidate in res.get("candidates", []):
            abbr = candidate.get("abbr")
            if abbr and normalize_name(abbr) == normalize_name(query_name):
                found = {**res, **candidate, "matched_target": target, "matched_by_abbr": True}
                if target != primary_target:
                    found["auto_corrected_from"] = GUBUN_LABELS.get(primary_target, primary_target)
                    found["auto_corrected_to"] = GUBUN_LABELS.get(target, target)
                return found

    primary_result["matched_target"] = primary_target
    primary_result["exact_match"] = False
    candidates = primary_result.get("candidates", [])
    if candidates:
        names = [item.get("name", "") for item in candidates if item.get("name")]
        primary_result["suggestions"] = difflib.get_close_matches(query_name, names, n=5, cutoff=0.25)
    else:
        primary_result["suggestions"] = []
    return primary_result


# ------------------------------------------------------------------
# 조회 결과 캐시 · 약칭/제명변경 해석 · 시행 예정 개정 확인
# ------------------------------------------------------------------
CACHE_TTL_SECONDS = 3600


@st.cache_resource
def _result_cache():
    """같은 명칭을 반복 조회하지 않도록 프로세스 안에 결과를 잠시 보관합니다."""
    return {}


def cached_check_one(oc, gubun, query_name):
    """check_one 결과를 1시간 보관합니다. 네트워크·파싱 오류는 보관하지 않습니다."""
    store = _result_cache()
    key = (gubun, normalize_name(query_name))
    hit = store.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL_SECONDS:
        return dict(hit[1])
    result = check_one(oc, gubun, query_name)
    if result.get("error") in (None, "검색결과 없음"):
        store[key] = (time.time(), dict(result))
    return result


def find_upcoming_date(oc, official_name, target):
    """시행 예정(미시행) 개정이 있으면 가장 이른 시행일(date)을 반환합니다. 없거나 실패하면 None."""
    params = {"OC": oc, "target": target, "type": "XML", "query": official_name, "display": 10, "nw": 2}
    try:
        parsed = parse_search_result(http_get(SEARCH_URL, params))
    except Exception:
        return None
    return pick_upcoming(parsed.get("candidates", []), official_name, today_kst())


def check_with_hints(oc, gubun, name, check_upcoming=False):
    """
    약칭·제명 변경 사전을 먼저 적용해 정식명칭으로 조회하고,
    필요하면 시행 예정 개정 여부까지 확인합니다.
    """
    hint = resolve_alias_or_rename(name)
    query = hint["target"] if hint else name
    result = dict(cached_check_one(oc, gubun, query))
    if hint:
        result["hint"] = hint
    if check_upcoming and not result.get("error") and result.get("name"):
        upcoming = find_upcoming_date(oc, result["name"], result.get("matched_target", "law"))
        if upcoming:
            result["upcoming_date"] = upcoming
    return result


def article_to_jo_code(article_text):
    """제2조, 10조의2 등의 조문 표기를 API용 6자리 JO 코드로 변환합니다."""
    match = re.fullmatch(r"\s*제?\s*(\d+)\s*조(?:\s*의\s*(\d+))?\s*", str(article_text))
    if not match:
        raise ValueError("조문은 '제2조' 또는 '제10조의2' 형식으로 입력해 주세요.")
    main_no = int(match.group(1))
    sub_no = int(match.group(2) or 0)
    if main_no > 9999 or sub_no > 99:
        raise ValueError("조문 번호 범위를 확인해 주세요.")
    return f"{main_no:04d}{sub_no:02d}"


def get_law_article(oc, law_id, article_text):
    """법제처 lawjosub API에서 현행 조문과 조문별 시행일·변경 표시를 조회합니다."""
    jo_code = article_to_jo_code(article_text)
    params = {"OC": oc, "target": "lawjosub", "type": "XML", "ID": str(law_id), "JO": jo_code}
    raw = http_get("https://www.law.go.kr/DRF/lawService.do", params)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        return {"error": f"조문 응답 XML을 해석하지 못했습니다: {e}"}

    def local_values(tag_names):
        wanted = {name.lower() for name in tag_names}
        values = []
        for node in root.iter():
            if node.tag.split("}")[-1].lower() in wanted and node.text and node.text.strip():
                values.append(node.text.strip())
        return values

    article_numbers = local_values(["조문번호"])
    titles = local_values(["조문제목"])
    contents = local_values(["조문내용", "항내용", "호내용", "목내용"])
    effective_dates = local_values(["조문시행일자"])
    changed = local_values(["조문변경여부"])
    law_names = local_values(["법령명_한글", "법령명한글"])
    if not article_numbers and not titles and not contents:
        return {"error": "해당 조문을 확인하지 못했습니다. 법령명과 조문 번호를 확인하고 공식 원문을 재확인해 주세요."}

    return {
        "law_name": law_names[0] if law_names else "",
        "article_no": article_numbers[0] if article_numbers else article_text,
        "title": titles[0] if titles else "",
        "content": "\n".join(contents),
        "effective_date": effective_dates[0] if effective_dates else "",
        "changed": changed[0] if changed else "",
        "jo_code": jo_code,
        "url": "https://www.law.go.kr",
    }


def lookup_law_article(oc, law_name, article_text):
    """법령명(약칭·구 명칭 포함)을 먼저 정식 검색한 뒤 법령 ID로 현행 조문을 조회합니다."""
    hint = resolve_alias_or_rename(law_name)
    expected_name = hint["target"] if hint else law_name
    found = cached_check_one(oc, "법령", expected_name)
    official_name = found.get("name") or ""
    law_id = found.get("law_id")
    if found.get("error") or not law_id:
        return {"error": "법령 ID를 확인하지 못했습니다. 법령명을 정확히 입력하거나 공식 사이트에서 확인해 주세요."}
    if found.get("matched_target", "law") != "law":
        return {
            "error": "행정규칙·자치법규는 조문 조회를 지원하지 않습니다. 공식 사이트에서 직접 확인해 주세요.",
            "official_name": official_name,
            "law_url": found.get("url") or "",
        }
    if normalize_name(official_name) != normalize_name(expected_name) and not found.get("matched_by_abbr"):
        return {
            "error": f"입력한 법령명과 검색된 정식 명칭이 다릅니다: {official_name}",
            "suggestions": found.get("suggestions", []),
            "official_name": official_name,
        }
    result = get_law_article(oc, law_id, article_text)
    result["official_name"] = official_name
    result["law_url"] = found.get("url") or ""
    if hint:
        result["hint"] = hint
    return result


# ------------------------------------------------------------------
# 결과표 생성 · 표시 공용 함수
# ------------------------------------------------------------------
def build_result_row(name, r, text=None, gubun_label=None, upcoming_checked=False):
    label, _bucket, note = classify(name, r)
    mentions, snippet = mention_info(text, name) if text else (0, "")
    if r.get("upcoming_date"):
        upcoming_cell = format_date(r["upcoming_date"].strftime("%Y%m%d"))
    else:
        upcoming_cell = "없음" if (upcoming_checked and not r.get("error")) else ("" if r.get("error") else "확인 안 함")
    row = {"입력 명칭": name}
    if gubun_label is not None:
        row["입력구분"] = gubun_label
    row.update({
        "검사 결과": label,
        "검색된 정식명칭": r.get("name") or "",
        "최근 제개정": r.get("change_type") or "",
        "공포일자": format_date(r.get("proclaim_date")),
        "최신 시행일자": format_date(r.get("enforce_date")),
        "시행 예정 개정": upcoming_cell,
        "소관부처": r.get("dept") or "",
        "유사 검색 후보": " / ".join(r.get("suggestions", [])),
        "문서 내 언급": mentions or "",
        "문맥 발췌": snippet,
        "공식 원문": r.get("url") or "",
        "조치 안내": note,
    })
    return row


def run_batch_check(oc, items, text=None, check_upcoming=False):
    """items: [(명칭, 구분)] 목록을 순서대로 조회해 결과 DataFrame을 만든다."""
    rows = []
    total = max(len(items), 1)
    progress = st.progress(0, text="검사 준비 중...")
    for i, (name, gubun_label) in enumerate(items):
        progress.progress((i + 1) / total, text=f"검사 중 ({i + 1}/{len(items)}): {name}")
        r = check_with_hints(oc, gubun_label or "법령", name, check_upcoming=check_upcoming)
        rows.append(build_result_row(
            name, r, text=text,
            gubun_label=gubun_label if gubun_label is not None else None,
            upcoming_checked=check_upcoming,
        ))
        time.sleep(0.3)
    progress.empty()
    df = pd.DataFrame(rows)
    # 전부 비어 있는 선택 열(문맥 발췌 등)은 화면에서 숨깁니다.
    keep = [c for c in df.columns if (df[c].astype(str) != "").any()]
    return df[keep]


def render_check_results(df):
    buckets = df["검사 결과"].map(bucket_of)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("✅ 명칭 일치", f"{int(buckets.isin(['ok', 'corrected']).sum())}건")
    c2.metric("🟣🟠 약칭·제명변경", f"{int(buckets.isin(['alias', 'renamed']).sum())}건")
    c3.metric("❗ 불일치·폐지표시", f"{int(buckets.isin(['mismatch', 'abolished']).sum())}건")
    c4.metric("⚠️ 추가 확인", f"{int(buckets.isin(['notfound', 'error']).sum())}건")
    st.warning(
        "이 검사는 검색된 정식 명칭과의 일치 여부를 확인합니다. "
        "검색 실패나 명칭 불일치만으로 법령의 폐지 여부를 단정하지 않습니다. "
        "시행일·개정 연혁·조문 적용 여부는 공식 원문에서 최종 확인하세요."
    )
    styled = df.style.apply(lambda row: [row_style(row["검사 결과"])] * len(row), axis=1)
    st.table(styled)  # 행별 글자색이 유지되도록 정적 표로 표시


def render_downloads(df, file_stem, source_label, article_df=None, key_prefix="dl"):
    now = datetime.now()
    sheets = {"요약": build_summary_df(df, now, source_label, article_df), "법령검토결과": df}
    if article_df is not None and len(article_df):
        sheets["조문검증"] = article_df
    stamp = now.strftime("%Y%m%d")
    d1, d2 = st.columns(2)
    d1.download_button(
        "📥 결과 엑셀 다운로드", data=excel_bytes_multi(sheets),
        file_name=f"{file_stem}_{stamp}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=f"{key_prefix}_xlsx",
    )
    d2.download_button(
        "📥 결과 CSV 다운로드", data=csv_safe(df).to_csv(index=False).encode("utf-8-sig"),
        file_name=f"{file_stem}_{stamp}.csv", mime="text/csv",
        key=f"{key_prefix}_csv",
    )


def article_row_style(label):
    bucket = {"✅": "ok", "🟠": "renamed", "⛔": "abolished"}.get(str(label)[:1], "notfound")
    bg, fg = STATUS_STYLE[bucket]
    return f"background-color: {bg}; color: {fg}"


def run_article_batch(oc, pairs):
    """[(법령명, 조문)] 목록의 현행 조문을 조회해 DataFrame으로 만든다."""
    rows = []
    total = max(len(pairs), 1)
    progress = st.progress(0, text="조문 검증 준비 중...")
    for i, (law, article, context) in enumerate(pairs):
        progress.progress((i + 1) / total, text=f"조문 조회 중 ({i + 1}/{len(pairs)}): {law} {article}")
        try:
            res = lookup_law_article(oc, law, article)
        except Exception as e:
            res = {"error": f"조회 오류: {e}"}
        label, note = classify_article(res)
        content = (res.get("content") or "").replace("\n", " ")
        rows.append({
            "법령명(문서)": law,
            "조문": article,
            "조문 검증 결과": label,
            "정식 법령명": res.get("official_name") or "",
            "조문 제목": res.get("title") or "",
            "조문 시행일자": format_date(res.get("effective_date")),
            "조문 변경 표시": res.get("changed") or "",
            "조문 내용(앞부분)": content[:140] + ("…" if len(content) > 140 else ""),
            "안내": note,
            "문서 속 문맥": context,
        })
        time.sleep(0.3)
    progress.empty()
    return pd.DataFrame(rows)


# ------------------------------------------------------------------
# 화면 구성
# ------------------------------------------------------------------
st.title("📋 제안요청서 법령·지침 최신화 체크 도구")
st.caption("국가법령정보센터(law.go.kr) Open API를 실시간으로 조회하여 "
           "법령명·시행일자·소관부처를 자동으로 확인합니다.")

with st.sidebar:
    st.header("⚙️ 설정")
    # 인증값은 소스코드나 화면에 노출하지 않고 배포환경의 Secrets/환경변수에서만 읽습니다.
    try:
        secret_oc = st.secrets.get("LAW_API_OC", "")
    except Exception:
        secret_oc = ""
    oc = str(secret_oc or os.getenv("LAW_API_OC", "")).strip()
    if oc:
        st.success("국가법령정보센터 API 인증 설정이 확인되었습니다.")
    else:
        st.warning(
            "API 인증 설정이 필요합니다. Streamlit Cloud의 앱 설정 > Secrets에 "
            + 'LAW_API_OC = "발급받은 OC 값"을 등록해 주세요.'
        )
    st.markdown("---")
    with st.expander("OC 인증값 설정 방법"):
        st.markdown(
            "1. Streamlit Community Cloud에서 이 앱의 Settings를 엽니다.\n"
            "2. Secrets 항목에 LAW_API_OC 값을 등록합니다.\n"
            "3. 앱을 재실행하면 인증값이 자동으로 적용됩니다.\n\n"
            "인증값은 GitHub 소스코드에 직접 입력하지 마세요."
        )
    st.markdown("---")
    check_upcoming = st.checkbox(
        "시행 예정(미시행) 개정도 확인",
        value=False,
        help="공포됐지만 아직 시행 전인 개정이 있는지 법령마다 1회 더 조회합니다. 검사 시간이 늘어납니다.",
    )
    with st.expander("ℹ️ 약칭·제명변경 내장 사전"):
        st.caption("자주 쓰는 약칭과 제명이 바뀐 것으로 알려진 법령을 자동으로 정식명칭으로 바꿔 조회합니다. "
                   "참고용이며 law_utils.py에서 항목을 추가할 수 있습니다.")
        st.dataframe(
            pd.DataFrame(
                [("약칭", k, v) for k, v in LAW_ALIASES.items()]
                + [("구 명칭", k, v[0]) for k, v in KNOWN_RENAMES.items()],
                columns=["구분", "입력(공백 제외)", "조회 명칭"],
            ),
            hide_index=True, use_container_width=True,
        )
    st.markdown("---")
    st.caption("💡 이 도구는 참고용 자동 체크이며, "
               "최종 인용 정확성은 law.go.kr 원문으로 재확인하시기 바랍니다.")

if not oc:
    st.info("왼쪽 사이드바에서 API 인증 설정 상태를 확인해 주세요. 인증값은 배포환경에서 자동으로 불러옵니다.")

tab0, tab1, tab2, tab3 = st.tabs([
    "📄 제안요청서 파일 검사 (권장)",
    "📝 법령명 직접 입력",
    "📊 엑셀로 여러 건 조회",
    "⚖️ 조문 내용 검증",
])

# ---- 탭 0: 제안요청서 파일 업로드 → 법령명 자동 추출 → 일괄 검사 ----
with tab0:
    st.subheader("제안요청서 파일을 올리면 법령명을 자동으로 찾아 검사합니다")
    st.caption(
        "문서 안의 법령·지침명을 추출하고 국가법령정보센터 검색 결과와 대조합니다. "
        "명칭 불일치·검색 실패를 폐지로 단정하지 않고 추가 확인 대상으로 구분합니다."
    )

    doc_file = st.file_uploader(
        "제안요청서 파일 업로드",
        type=["hwp", "hwpx", "docx", "pdf", "txt"],
        help="한글(hwp/hwpx), 워드(docx), 텍스트 PDF, TXT 파일을 지원합니다. 이미지 스캔 PDF는 제외됩니다.",
        key="doc_upload",
    )

    with st.expander("📋 파일 없이 본문을 붙여넣어 검사하기"):
        pasted_text = st.text_area(
            "제안요청서의 관련 법령 부분을 복사해서 붙여넣으세요",
            height=180,
            placeholder="예:\n1. 「개인정보 보호법」\n2. 「전자정부법」 제45조\n3. 「지능정보화 기본법」",
            key="pasted_text",
        )

    doc_text = None
    read_error = None

    if doc_file is not None:
        with st.spinner("문서에서 텍스트를 추출하는 중..."):
            doc_text, read_error = read_document_text(doc_file)
        if read_error:
            st.error(read_error)
        source_label = doc_file.name
    elif pasted_text and pasted_text.strip():
        doc_text = pasted_text
        source_label = "붙여넣은 본문"
    else:
        source_label = ""

    if doc_text:
        doc_key = hashlib.md5(doc_text.encode("utf-8", "ignore")).hexdigest()
        found_laws = extract_law_names(doc_text)

        if not found_laws:
            st.warning(
                "문서에서 법령명을 찾지 못했습니다. "
                "법령명이 「 」 표기 없이 문장 속에 섞여 있으면 인식이 어려울 수 있습니다. "
                "아래 '법령명 직접 입력' 탭을 이용하거나, 관련 법령 부분만 붙여넣어 보세요."
            )
        else:
            st.success(f"문서에서 법령·지침 {len(found_laws)}건을 찾았습니다.")
            article_refs = extract_article_refs(doc_text)
            if article_refs:
                st.info(
                    f"조문 인용 {len(article_refs)}건도 발견했습니다: "
                    + ", ".join(article_refs[:20])
                    + (" 등" if len(article_refs) > 20 else "")
                    + " · 아래 '인용 조문 일괄 검증'에서 법령+조문 쌍을 실제 조문과 대조할 수 있습니다."
                )

            # 사용자가 추출 결과를 확인/수정할 수 있게 표시
            edited = st.data_editor(
                pd.DataFrame({"검사대상 법령·지침명": found_laws}),
                use_container_width=True,
                num_rows="dynamic",
                key="extracted_editor",
            )
            st.caption("💡 잘못 추출된 항목은 위 표에서 직접 지우거나 고칠 수 있습니다.")

            if st.button("🔍 전체 검사 시작", type="primary", disabled=not oc, key="doc_check_btn"):
                targets = [
                    str(v).strip() for v in edited["검사대상 법령·지침명"].tolist()
                    if str(v).strip() and str(v).strip().lower() != "nan"
                ]
                if not targets:
                    st.warning("검사할 법령·지침명이 없습니다. 표에 항목을 추가해 주세요.")
                else:
                    df = run_batch_check(
                        oc, [(t, None) for t in targets], text=doc_text, check_upcoming=check_upcoming
                    )
                    st.session_state["doc_results"] = {"key": doc_key, "df": df}
                    st.session_state.pop("article_results", None)

        # --- 저장된 검사 결과 표시 (다운로드 버튼을 눌러도 화면이 유지됩니다) ---
        saved = st.session_state.get("doc_results")
        if saved and saved["key"] == doc_key:
            render_check_results(saved["df"])

        # --- 법령 + 조문 쌍 일괄 검증 ---
        pairs = extract_law_article_pairs(doc_text)
        st.markdown("#### 🔗 인용 조문 일괄 검증")
        if not pairs:
            st.caption("「법령명」 제N조 형태로 인용된 조문을 찾지 못했습니다.")
        else:
            st.caption(
                f"「법령명」 제N조 형태의 인용 {len(pairs)}건을 찾았습니다. "
                "현행 조문이 존재하는지, 삭제된 조문은 아닌지 확인합니다. "
                "(행정규칙·자치법규 조문은 지원하지 않으며, '같은 법'은 바로 앞 법령으로 연결합니다.)"
            )
            pair_edit = st.data_editor(
                pd.DataFrame(pairs).rename(columns={"law": "법령명", "article": "조문", "context": "문서 속 문맥"}),
                use_container_width=True, num_rows="dynamic", key="pair_editor",
            )
            max_pairs = st.slider("최대 검증 건수", 1, 60, min(max(len(pairs), 1), 30), key="pair_max",
                                  help="조문 1건당 API를 여러 번 호출하므로 건수가 많으면 오래 걸립니다.")
            if st.button("🔎 인용 조문 일괄 검증", disabled=not oc, key="pair_check_btn"):
                targets = [
                    (str(r["법령명"]).strip(), str(r["조문"]).strip(), str(r.get("문서 속 문맥") or ""))
                    for r in pair_edit.to_dict("records")
                    if str(r.get("법령명") or "").strip() not in ("", "nan")
                    and str(r.get("조문") or "").strip() not in ("", "nan")
                ][:max_pairs]
                if not targets:
                    st.warning("검증할 법령·조문이 없습니다.")
                else:
                    st.session_state["article_results"] = {"key": doc_key, "df": run_article_batch(oc, targets)}

            saved_art = st.session_state.get("article_results")
            if saved_art and saved_art["key"] == doc_key:
                adf = saved_art["df"]
                a_labels = adf["조문 검증 결과"].astype(str)
                a1, a2, a3 = st.columns(3)
                a1.metric("✅ 조문 확인", f"{int(a_labels.str.startswith('✅').sum())}건")
                a2.metric("⛔🟠 삭제·변경 표시", f"{int(a_labels.str.startswith(('⛔', '🟠')).sum())}건")
                a3.metric("⚠️ 추가 확인", f"{int((~a_labels.str.startswith(('✅', '⛔', '🟠'))).sum())}건")
                st.table(adf.style.apply(lambda row: [article_row_style(row["조문 검증 결과"])] * len(row), axis=1))

        if saved and saved["key"] == doc_key:
            art_df = None
            saved_art = st.session_state.get("article_results")
            if saved_art and saved_art["key"] == doc_key:
                art_df = saved_art["df"]
            render_downloads(saved["df"], "제안요청서_법령검사결과", source_label, art_df, key_prefix="doc")

# ---- 탭 1: 단건 직접 입력 조회 ----
with tab1:
    st.subheader("법령명을 입력하면 바로 조회합니다")
    col1, col2 = st.columns([3, 1])
    with col1:
        query_name = st.text_input("법령·지침명", placeholder="예: 개인정보 보호법 (약칭도 가능: 국가계약법)", key="single_query")
    with col2:
        gubun = st.selectbox("구분", ["법령", "행정규칙", "자치법규"], key="single_gubun")

    if st.button("🔍 조회하기", type="primary", disabled=not oc):
        if not query_name.strip():
            st.warning("법령·지침명을 입력해주세요.")
        else:
            with st.spinner(f"'{query_name}' 조회 중..."):
                result = check_with_hints(oc, gubun, query_name.strip(), check_upcoming=check_upcoming)

            label, bucket, note = classify(query_name.strip(), result)
            official_name = result.get("name") or ""
            if bucket in ("ok",):
                st.success(f"{label} — {note}")
            elif bucket in ("corrected", "alias", "renamed"):
                st.info(f"{label} — {note}")
            elif bucket in ("mismatch", "abolished"):
                st.warning(f"{label} — {note}")
            else:
                st.error(f"{label} — {note}")
                st.caption("법령명을 다시 확인하시거나, law.go.kr에서 직접 검색해보세요.")

            if result.get("suggestions"):
                st.caption("유사 검색 후보: " + " / ".join(result["suggestions"]))

            if not result.get("error"):
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("조회된 정식명칭", official_name or "-")
                c2.metric("공포일자", format_date(result.get("proclaim_date")) or "-")
                c3.metric("최신 시행일자", format_date(result.get("enforce_date")) or "-")
                c4.metric("소관부처", result.get("dept") or "-")
                if result.get("change_type"):
                    st.caption(f"최근 제개정 구분: {result['change_type']}")
                if check_upcoming:
                    if result.get("upcoming_date"):
                        st.warning(f"시행 예정 개정이 있습니다: {format_date(result['upcoming_date'].strftime('%Y%m%d'))} 시행")
                    else:
                        st.caption("확인된 시행 예정 개정은 없습니다.")
                if result.get("url"):
                    st.link_button("국가법령정보센터 원문 열기", result["url"])

# ---- 탭 3: 법령명 + 조문 번호로 현행 조문 본문 조회 ----
with tab3:
    st.subheader("법령의 특정 조문이 실제로 존재하는지 확인합니다")
    st.caption(
        "법령명을 정식 검색한 다음 법제처 현행 조문 API에서 조문 본문과 조문별 시행일·변경 표시를 조회합니다. "
        "과거 기준일의 조문이나 부칙 경과조치까지 판정하는 기능은 아닙니다."
    )
    article_col1, article_col2 = st.columns([3, 1])
    with article_col1:
        article_law_name = st.text_input(
            "법령명", placeholder="예: 개인정보 보호법", key="article_law_name"
        )
    with article_col2:
        article_number = st.text_input(
            "조문 번호", placeholder="예: 제29조 또는 제10조의2", key="article_number"
        )

    if st.button("🔎 조문 검증 및 본문 조회", type="primary", disabled=not oc, key="article_lookup_btn"):
        if not article_law_name.strip() or not article_number.strip():
            st.warning("법령명과 조문 번호를 모두 입력해 주세요.")
        else:
            try:
                with st.spinner("법령과 조문을 국가법령정보센터에서 조회하고 있습니다..."):
                    article_result = lookup_law_article(oc, article_law_name.strip(), article_number.strip())
                if article_result.get("error"):
                    st.warning(article_result["error"])
                    if article_result.get("suggestions"):
                        st.caption("유사 법령 후보: " + " / ".join(article_result["suggestions"]))
                    if article_result.get("law_url"):
                        st.link_button("국가법령정보센터 법령 원문 열기", article_result["law_url"])
                else:
                    art_label, art_note = classify_article(article_result)
                    if art_label.startswith("✅"):
                        st.success("법령명과 조문을 조회했습니다. 아래는 현행 조문 API 응답입니다.")
                    else:
                        st.warning(f"{art_label} — {art_note}")
                    if article_result.get("hint"):
                        st.info(article_result["hint"]["note"] + f" (조회 명칭: {article_result['hint']['target']})")
                    st.markdown(f"**법령:** {article_result.get('official_name') or article_result.get('law_name')}")
                    st.markdown(f"**조문:** {article_result.get('article_no')} {article_result.get('title')}")
                    d1, d2 = st.columns(2)
                    d1.metric("조문 시행일자", format_date(article_result.get("effective_date")) or "정보 없음")
                    d2.metric("조문 변경 표시", article_result.get("changed") or "정보 없음")
                    st.text_area(
                        "조회된 조문 내용",
                        value=article_result.get("content") or "API 응답에 조문 본문이 없습니다. 공식 원문을 확인해 주세요.",
                        height=260,
                        disabled=True,
                    )
                    if article_result.get("law_url"):
                        st.link_button("국가법령정보센터 법령 원문 열기", article_result["law_url"])
                    st.caption(
                        "주의: 이 기능은 현행 조문 조회입니다. 과거 특정 기준일의 적용 조문, "
                        "개정 전후 비교, 부칙의 경과조치, 조문 해석을 자동 판정하지 않습니다."
                    )
            except Exception as e:
                st.error(f"조문 조회 중 오류가 발생했습니다: {e}")


# ---- 탭 2: 엑셀 업로드로 일괄 조회 ----
with tab2:
    st.subheader("여러 법령을 한번에 조회합니다")
    st.caption("엑셀(.xlsx) 파일에 '법령명', '구분'(선택) 컬럼이 있으면 업로드해서 일괄 조회할 수 있습니다.")

    sample_df = pd.DataFrame({
        "구분": ["법령", "법령", "행정규칙"],
        "법령명": ["개인정보 보호법", "전자정부법", "지방자치단체를 당사자로 하는 계약에 관한 법률 시행령"],
    })
    st.download_button(
        "📥 샘플 엑셀 양식 다운로드",
        data=excel_bytes_multi({"법령목록": sample_df}),
        file_name="법령목록_샘플.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    uploaded = st.file_uploader("엑셀 또는 CSV 파일 업로드", type=["xlsx", "csv"])

    if uploaded is not None:
        df = None
        try:
            if uploaded.name.endswith(".csv"):
                try:
                    df = pd.read_csv(uploaded)
                except UnicodeDecodeError:
                    uploaded.seek(0)
                    df = pd.read_csv(uploaded, encoding="cp949")
            else:
                df = pd.read_excel(uploaded)
        except Exception as e:
            st.error(f"파일을 읽지 못했습니다: {e}")

        if df is not None:
            batch_key = f"{uploaded.name}:{uploaded.size}"
            name_col = None
            for cand in ["법령명", "법령·지침명", "법령지침명"]:
                if cand in df.columns:
                    name_col = cand
                    break
            gubun_col = "구분" if "구분" in df.columns else None

            if name_col is None:
                st.error("'법령명' 컬럼을 찾을 수 없습니다. 샘플 양식을 참고해주세요.")
            else:
                st.dataframe(df, use_container_width=True)
                if st.button("🔍 전체 일괄 조회", type="primary", disabled=not oc):
                    items = []
                    for row in df.to_dict("records"):
                        name = str(row.get(name_col, "")).strip()
                        if not name or name == "nan":
                            continue
                        gubun_val = str(row.get(gubun_col, "법령")).strip() if gubun_col else "법령"
                        items.append((name, gubun_val if gubun_val in TARGET_MAP else "법령"))
                    if not items:
                        st.warning("조회할 법령명이 없습니다.")
                    else:
                        st.session_state["batch_results"] = {
                            "key": batch_key,
                            "df": run_batch_check(oc, items, check_upcoming=check_upcoming),
                        }

                saved_batch = st.session_state.get("batch_results")
                if saved_batch and saved_batch["key"] == batch_key:
                    render_check_results(saved_batch["df"])
                    render_downloads(saved_batch["df"], "법령체크결과", uploaded.name, key_prefix="batch")
