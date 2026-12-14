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
                "proclaim_date": find_first_text(item, ["공포일자"]),
                "enforce_date": find_first_text(item, ["시행일자"]),
                "dept": find_first_text(item, ["소관부처명", "소관부처"]),
                "url": find_first_text(item, ["법령상세링크", "행정규칙상세링크", "자치법규상세링크"]),
            })
    if not items:
        return {"error": "검색결과가 없거나 응답 구조를 해석하지 못함"}
    return {**items[0], "candidates": items, "error": None}


def format_date(raw):
    if not raw:
        return ""
    raw = raw.strip()
    if re.fullmatch(r"\d{8}", raw):
        return f"{raw[:4]}.{raw[4:6]}.{raw[6:]}"
    return raw


def normalize_name(s):
    if not s:
        return ""
    return re.sub(r"\s+", "", s)


# ------------------------------------------------------------------
# 제안요청서 본문에서 법령명 자동 추출
# ------------------------------------------------------------------
LAW_SUFFIXES = (
    "법", "법률", "시행령", "시행규칙", "기본법",
    "지침", "고시", "예규", "훈령", "조례", "규칙", "요령", "기준",
)

NOISE_PATTERNS = [
    re.compile(r'^제\s*\d+\s*장'),
    re.compile(r'다음\s*각\s*호'),
    re.compile(r'수행자'),
    re.compile(r'^(관련|기타|해당|위|아래)\s'),
    re.compile(r'(관련|각\s*호의)\s*법'),
    re.compile(r'^(및|또|그|이하|령)'),
    re.compile(r'하여야|해야|한다$|따른다$'),
    re.compile(r'^\s*$'),
]

SHORT_LAW_WHITELIST = {
    "민법", "상법", "헌법", "형법", "세법", "특허법", "저작권법",
}


def clean_law_name(name):
    """추출된 문자열에서 조항·부가설명·번호·조사를 떼어내 법령명만 남긴다."""
    if not name:
        return ""
    s = name.strip()
    s = re.sub(r'^\s*\d+[.)]\s*', '', s)
    s = re.sub(r'^[ㅇ□○·▪▫◦\-\s]+', '', s)
    s = re.sub(r'\s*제\s*\d+\s*조.*$', '', s)
    s = re.sub(r'\s*제\s*\d+\s*항.*$', '', s)
    s = re.sub(r'\s*\([^)]*\)\s*$', '', s)
    s = re.sub(r'(및|과|와|등|을|를|은|는|이|가)$', '', s).strip()
    s = re.sub(r'\s+', ' ', s)
    return s.strip()


def looks_like_law(name):
    """법령명처럼 보이는지 판정해 문장 조각 등 노이즈를 걸러낸다."""
    if not name or len(name) < 2 or len(name) > 45:
        return False
    if not name.endswith(LAW_SUFFIXES):
        return False
    # 일반 문장의 끝에 붙은 "방법"을 법령명으로 오인하는 사례 방지
    if re.search(r"(평가|추진|수행|운영|관리|적용|산정|선정)?\s*기준?\s*및\s*방법$|방법$", name):
        return False
    if any(word in name for word in ("평가 기준", "작성 방법", "추진 방법", "수행 방법")):
        return False
    for pat in NOISE_PATTERNS:
        if pat.search(name):
            return False
    if name.endswith("법") and len(name) <= 3 and name not in SHORT_LAW_WHITELIST:
        return False
    return True


def extract_law_names(text):
    """
    본문에서 법령명을 추출한다.
    공문서는 법령명을 「 」 안에 넣는 관행이 있어 이를 1차 기준으로 삼고,
    낫표가 거의 없는 문서는 줄 단위 목록 형태만 보조로 인정한다.
    """
    results = []
    bracket_matches = re.findall(r'[「『]([^」』]{2,60})[」』]', text)
    for m in bracket_matches:
        c = clean_law_name(m)
        if looks_like_law(c) and c not in results:
            results.append(c)

    if len(bracket_matches) < 2:
        for line in text.split('\n'):
            line = line.strip()
            if not line or len(line) > 50:
                continue
            c = clean_law_name(line)
            if looks_like_law(c) and c not in results:
                results.append(c)

    return results


def extract_article_refs(text):
    """본문에서 조문 인용 표현을 추출합니다(조문 내용의 법적 유효성 검증과는 별개)."""
    pattern = r"제\s*\d+\s*조(?:의\s*\d+)?(?:\s*제\s*\d+\s*항)?"
    found = re.findall(pattern, text or "")
    return list(dict.fromkeys(re.sub(r"\s+", "", item) for item in found))


def excel_bytes(dataframe):
    """검토 결과를 엑셀 파일로 변환합니다."""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        dataframe.to_excel(writer, index=False, sheet_name="법령검토결과")
        ws = writer.sheets["법령검토결과"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for column_cells in ws.columns:
            max_length = max(len(str(cell.value or "")) for cell in column_cells)
            ws.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 2, 12), 55)
    return output.getvalue()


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

    other_targets = [t for t in ("law", "admrul", "ordin") if t != primary_target]
    for alt_target in other_targets:
        alt_result = _search_one_target(oc, alt_target, query_name)
        exact = exact_candidate(alt_result)
        if exact:
            return {
                **alt_result, **exact, "matched_target": alt_target,
                "auto_corrected_from": GUBUN_LABELS.get(primary_target, primary_target),
                "auto_corrected_to": GUBUN_LABELS.get(alt_target, alt_target),
            }

    primary_result["matched_target"] = primary_target
    primary_result["exact_match"] = False
    candidates = primary_result.get("candidates", [])
    if candidates:
        names = [item.get("name", "") for item in candidates if item.get("name")]
        primary_result["suggestions"] = difflib.get_close_matches(query_name, names, n=5, cutoff=0.25)
    else:
        primary_result["suggestions"] = []
    return primary_result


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
    """법령명을 먼저 정식 검색한 뒤 법령 ID로 현행 조문을 조회합니다."""
    found = check_one(oc, "법령", law_name)
    official_name = found.get("name") or ""
    law_id = found.get("law_id")
    if found.get("error") or not law_id:
        return {"error": "법령 ID를 확인하지 못했습니다. 법령명을 정확히 입력하거나 공식 사이트에서 확인해 주세요."}
    if normalize_name(official_name) != normalize_name(law_name):
        return {
            "error": f"입력한 법령명과 검색된 정식 명칭이 다릅니다: {official_name}",
            "suggestions": found.get("suggestions", []),
            "official_name": official_name,
        }
    result = get_law_article(oc, law_id, article_text)
    result["official_name"] = official_name
    result["law_url"] = found.get("url") or ""
    return result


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
            "3. 앱을 재실행하면 인증값이 자동으로 적용됩니다.\\n\n"
            "인증값은 GitHub 소스코드에 직접 입력하지 마세요."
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
            placeholder="예:\n1. 「개인정보 보호법」\n2. 「전자정부법」 제45조\n3. 「국가정보화 기본법」",
            key="pasted_text",
        )

    doc_text = None
    read_error = None

    if doc_file is not None:
        with st.spinner("문서에서 텍스트를 추출하는 중..."):
            doc_text, read_error = read_document_text(doc_file)
        if read_error:
            st.error(read_error)
    elif pasted_text and pasted_text.strip():
        doc_text = pasted_text

    if doc_text:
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
                    + " · 조문 번호 추출 기능이며 조문 내용의 개정·적용 여부는 별도 확인이 필요합니다."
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
                results = []
                progress = st.progress(0, text="검사 준비 중...")
                for i, name in enumerate(targets):
                    progress.progress((i + 1) / len(targets), text=f"검사 중: {name}")
                    r = check_one(oc, "법령", name)
                    official_name = r.get("name") or ""
                    is_match = official_name and normalize_name(official_name) == normalize_name(name)
                    if r.get("error"):
                        if r.get("error") == "검색결과 없음":
                            status = "⚠️ 검색결과 없음"
                            note = "현재 검색 결과가 없습니다. 폐지로 단정하지 말고 명칭·구분·연혁을 공식 사이트에서 확인하세요."
                        else:
                            status = "⚠️ 확인필요"
                            note = "API 또는 응답 처리 오류입니다. 검색 실패만으로 폐지 여부를 판단할 수 없습니다."
                    elif is_match and r.get("auto_corrected_from"):
                        status = "🔵 명칭 일치(구분 보정)"
                        note = f"{r.get('auto_corrected_to')}(으)로 분류되어 확인됨"
                    elif is_match:
                        status = "✅ 명칭 일치"
                        note = "검색된 정식 명칭과 일치합니다. 시행일·연혁은 원문에서 최종 확인하세요."
                    else:
                        status = "❗ 명칭 불일치"
                        note = "개정·명칭 변경·입력 오류 가능성이 있습니다. 불일치만으로 폐지로 판단하지 마세요."
                    results.append({
                        "문서에 적힌 명칭": name,
                        "검사 결과": status,
                        "검색된 정식명칭": official_name,
                        "유사 검색 후보": " / ".join(r.get("suggestions", [])),
                        "최신 시행일자": format_date(r.get("enforce_date")),
                        "소관부처": r.get("dept") or "",
                        "공식 원문": r.get("url") or "",
                        "조치 안내": note,
                    })
                    time.sleep(0.3)
                progress.empty()

                result_df = pd.DataFrame(results)

                # 요약
                n_ok = sum(1 for r in results if r["검사 결과"].startswith("✅"))
                n_warn = sum(1 for r in results if r["검사 결과"].startswith("❗"))
                n_check = len(results) - n_ok - n_warn

                c1, c2, c3 = st.columns(3)
                c1.metric("✅ 명칭 일치", f"{n_ok}건")
                c2.metric("❗ 명칭 불일치", f"{n_warn}건")
                c3.metric("⚠️ 추가 확인", f"{n_check}건")

                st.warning(
                    "이 검사는 검색된 정식 명칭과의 일치 여부를 확인합니다. "
                    "검색 실패나 명칭 불일치만으로 법령의 폐지 여부를 단정하지 않습니다. "
                    "시행일·개정 연혁·조문 적용 여부는 공식 원문에서 최종 확인하세요."
                )

                def highlight_status(row):
                    if row["검사 결과"].startswith("✅"):
                        return ["background-color: #D1FAE5; color: #14532D"] * len(row)
                    elif row["검사 결과"].startswith("❗"):
                        return ["background-color: #FEE2E2; color: #7F1D1D"] * len(row)
                    elif row["검사 결과"].startswith("🔵"):
                        return ["background-color: #DBEAFE; color: #1E3A8A"] * len(row)
                    else:
                        return ["background-color: #FEF3C7; color: #78350F"] * len(row)

                styled_results = result_df.style.apply(highlight_status, axis=1)
                st.dataframe(styled_results, use_container_width=True)

                st.download_button(
                    "📥 검사 결과 엑셀 다운로드",
                    data=excel_bytes(result_df),
                    file_name=f"제안요청서_법령검사결과_{datetime.now().strftime('%Y%m%d')}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
                st.download_button(
                    "📥 검사 결과 CSV 다운로드",
                    data=result_df.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"제안요청서_법령검사결과_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                )

# ---- 탭 1: 단건 직접 입력 조회 ----
with tab1:
    st.subheader("법령명을 입력하면 바로 조회합니다")
    col1, col2 = st.columns([3, 1])
    with col1:
        query_name = st.text_input("법령·지침명", placeholder="예: 개인정보 보호법", key="single_query")
    with col2:
        gubun = st.selectbox("구분", ["법령", "행정규칙", "자치법규"], key="single_gubun")

    if st.button("🔍 조회하기", type="primary", disabled=not oc):
        if not query_name.strip():
            st.warning("법령·지침명을 입력해주세요.")
        else:
            with st.spinner(f"'{query_name}' 조회 중..."):
                result = check_one(oc, gubun, query_name.strip())

            if result.get("error"):
                st.error(f"❌ 확인필요: {result['error']}")
                st.caption("법령명을 다시 확인하시거나, law.go.kr에서 직접 검색해보세요.")
            else:
                official_name = result.get("name") or ""
                is_match = normalize_name(official_name) == normalize_name(query_name)
                corrected_from = result.get("auto_corrected_from")
                corrected_to = result.get("auto_corrected_to")

                if is_match and not corrected_from:
                    st.success("✅ 검색된 정식 명칭과 일치합니다.")
                elif is_match and corrected_from:
                    st.info(
                        f"🔵 명칭 일치: '{corrected_from}'에서 찾지 못해 "
                        f"'{corrected_to}'로 구분을 보정해 확인했습니다."
                    )
                else:
                    st.warning(
                        "⚠️ 명칭이 일치하지 않습니다. 개정·명칭 변경·입력 오류 가능성이 있으며, "
                        "이 결과만으로 폐지 여부를 판단할 수 없습니다."
                    )

                if result.get("suggestions"):
                    st.caption("유사 검색 후보: " + " / ".join(result["suggestions"]))

                c1, c2, c3, c4 = st.columns(4)
                c1.metric("조회된 정식명칭", official_name or "-")
                c2.metric("공포일자", format_date(result.get("proclaim_date")) or "-")
                c3.metric("최신 시행일자", format_date(result.get("enforce_date")) or "-")
                c4.metric("소관부처", result.get("dept") or "-")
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
                    st.success("법령명과 조문을 조회했습니다. 아래는 현행 조문 API 응답입니다.")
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
        data=excel_bytes(sample_df),
        file_name="법령목록_샘플.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    uploaded = st.file_uploader("엑셀 또는 CSV 파일 업로드", type=["xlsx", "csv"])

    if uploaded is not None:
        try:
            if uploaded.name.endswith(".csv"):
                df = pd.read_csv(uploaded)
            else:
                df = pd.read_excel(uploaded)
        except Exception as e:
            st.error(f"파일을 읽지 못했습니다: {e}")
            df = None

        if df is not None:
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
                    results = []
                    progress = st.progress(0, text="조회 준비 중...")
                    rows = df.to_dict("records")
                    for i, row in enumerate(rows):
                        name = str(row.get(name_col, "")).strip()
                        gubun_val = str(row.get(gubun_col, "법령")).strip() if gubun_col else "법령"
                        if not name or name == "nan":
                            continue
                        progress.progress((i + 1) / len(rows), text=f"조회 중: {name}")
                        r = check_one(oc, gubun_val, name)
                        official_name = r.get("name") or ""
                        is_match = official_name and normalize_name(official_name) == normalize_name(name)
                        if r.get("error"):
                            status = "검색결과 없음" if r.get("error") == "검색결과 없음" else "확인필요"
                        elif is_match and r.get("auto_corrected_from"):
                            status = "명칭 일치(구분 보정)"
                        elif is_match:
                            status = "명칭 일치"
                        else:
                            status = "명칭 불일치(추가 확인)"
                        results.append({
                            "입력명": name,
                            "입력구분": gubun_val,
                            "조회된정식명칭": official_name,
                            "유사 검색 후보": " / ".join(r.get("suggestions", [])),
                            "공포일자": format_date(r.get("proclaim_date")),
                            "최신시행일자": format_date(r.get("enforce_date")),
                            "소관부처": r.get("dept") or "",
                            "공식 원문": r.get("url") or "",
                            "검사결과": status,
                            "비고": r.get("error", "") or "",
                        })
                        time.sleep(0.3)
                    progress.empty()

                    result_df = pd.DataFrame(results)

                    def highlight(row):
                        if str(row["검사결과"]).startswith("명칭 일치"):
                            return ["background-color: #D1FAE5; color: #14532D"] * len(row)
                        elif str(row["검사결과"]).startswith("명칭 불일치"):
                            return ["background-color: #FEE2E2; color: #7F1D1D"] * len(row)
                        else:
                            return ["background-color: #FEF3C7; color: #78350F"] * len(row)

                    st.dataframe(
                        result_df.style.apply(highlight, axis=1).set_properties(**{"color": "#202124"}),
                        use_container_width=True,
                    )
                    st.download_button(
                        "📥 결과 엑셀 다운로드", data=excel_bytes(result_df),
                        file_name=f"법령체크결과_{datetime.now().strftime('%Y%m%d')}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                    csv_data = result_df.to_csv(index=False).encode("utf-8-sig")
                    st.download_button(
                        "📥 결과 CSV 다운로드", data=csv_data,
                        file_name=f"법령체크결과_{datetime.now().strftime('%Y%m%d')}.csv",
                        mime="text/csv",
                    )
