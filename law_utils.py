# -*- coding: utf-8 -*-
"""
제안요청서 법령·지침 체크 도구 — 순수 로직 모듈
=================================================
Streamlit·네트워크에 의존하지 않는 함수만 모아 두어 단위 테스트가 가능합니다.
(법령명 추출, 약칭/제명변경 해석, 조문 인용 추출, 결과 분류, 엑셀 생성 등)
"""
import io
import re
from datetime import datetime, timedelta, timezone

import pandas as pd

KST = timezone(timedelta(hours=9))


def today_kst():
    return datetime.now(KST).date()


# ------------------------------------------------------------------
# 공통 문자열 유틸
# ------------------------------------------------------------------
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


def parse_ymd(raw):
    """'20260101' 또는 '2026.01.01' 형태를 date로 변환. 실패하면 None."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if len(digits) != 8:
        return None
    try:
        return datetime.strptime(digits, "%Y%m%d").date()
    except ValueError:
        return None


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
    공백 차이만 있는 중복(예: '개인정보보호법' / '개인정보 보호법')은 하나로 합친다.
    """
    results = []
    seen = set()

    def add(candidate):
        key = normalize_name(candidate)
        if key not in seen:
            seen.add(key)
            results.append(candidate)

    bracket_matches = re.findall(r'[「『]([^」』]{2,60})[」』]', text)
    for m in bracket_matches:
        c = clean_law_name(m)
        if looks_like_law(c):
            add(c)

    if len(bracket_matches) < 2:
        for line in text.split('\n'):
            line = line.strip()
            if not line or len(line) > 50:
                continue
            c = clean_law_name(line)
            if looks_like_law(c):
                add(c)

    return results


def extract_article_refs(text):
    """본문에서 조문 인용 표현을 추출합니다(조문 내용의 법적 유효성 검증과는 별개)."""
    pattern = r"제\s*\d+\s*조(?:의\s*\d+)?(?:\s*제\s*\d+\s*항)?"
    found = re.findall(pattern, text or "")
    return list(dict.fromkeys(re.sub(r"\s+", "", item) for item in found))


# ------------------------------------------------------------------
# 법령명 + 조문 번호 '쌍' 추출  (예: 「개인정보 보호법」 제29조)
# ------------------------------------------------------------------
_ART_TOKEN = r"제\s*\d+\s*조(?:\s*의\s*\d+)?"
_ART_TAIL = (
    r"(?:\s*제\s*\d+\s*[항호]"                       # 제1항, 제2호
    r"|\s*[,，、]?\s*(?:및|또는|과|와)?\s*" + _ART_TOKEN + r")*"  # 및 제5조
)
_PAIR_RE = re.compile(
    # (A) 낫표 안에 조문까지 들어 있는 경우: 「개인정보 보호법 제29조」
    r"[「『](?P<inlaw>[^」』]{2,70}?)\s*(?P<inarts>제\s*\d+\s*조[^」』]{0,40})[」』]"
    # (B) 「법령명」 또는 같은 법 + 조문: 「개인정보 보호법」 제29조
    r"|(?:[「『](?P<law>[^」』]{2,70})[」』]|(?P<same>같은\s*법|동법))"
    r"(?P<sub>\s*시행령|\s*시행규칙)?"
    r"(?:\s*\([^)]{0,40}\))?"
    r"\s*(?:에\s*따른|에서\s*정한|상의|의)?\s*"
    r"(?P<arts>" + _ART_TOKEN + _ART_TAIL + r")"
)
_ART_PARTS_RE = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?")


def _article_labels(arts_text):
    labels = []
    for main_no, sub_no in _ART_PARTS_RE.findall(arts_text):
        label = f"제{int(main_no)}조" + (f"의{int(sub_no)}" if sub_no else "")
        if label not in labels:
            labels.append(label)
    return labels


def extract_law_article_pairs(text):
    """
    '「법령명」 제N조' 형태의 인용을 (법령명, 조문) 쌍으로 추출한다.
    - '「법」 시행령 제N조'는 시행령 조문으로 취급한다.
    - '같은 법 제N조'는 직전에 나온 법령에 연결한다.
    - 법령명이 법령처럼 보이지 않으면(문장 조각 등) 제외한다.
    반환: [{"law": str, "article": str, "context": str}, ...]  (중복 제거, 등장 순서 유지)
    """
    pairs, seen = [], set()
    last_law = None
    flat = re.sub(r"\s+", " ", text or "")

    for m in _PAIR_RE.finditer(flat):
        if m.group("inlaw") is not None:
            raw_law, arts_text = m.group("inlaw"), m.group("inarts")
        else:
            raw_law, arts_text = m.group("law"), m.group("arts")
        if raw_law is not None:
            law = clean_law_name(raw_law)
            if not looks_like_law(law):
                continue
            last_law = law
        else:                              # 같은 법 / 동법
            if not last_law:
                continue
            law = last_law
        sub = (m.group("sub") or "").strip()
        if sub and not law.endswith(sub):
            law = f"{law} {sub}"
        for label in _article_labels(arts_text):
            key = (normalize_name(law), label)
            if key in seen:
                continue
            seen.add(key)
            start = max(0, m.start() - 15)
            pairs.append({
                "law": law,
                "article": label,
                "context": flat[start:m.end() + 15].strip(),
            })
    return pairs


def mention_info(text, name, width=35):
    """문서 안에서 해당 명칭이 몇 번 나오는지와 첫 문맥 발췌를 돌려준다."""
    flat = re.sub(r"\s+", " ", text or "")
    chars = [re.escape(c) for c in normalize_name(name)]
    if not chars:
        return 0, ""
    matches = list(re.finditer(r"\s*".join(chars), flat))
    if not matches:
        return 0, ""
    first = matches[0]
    start = max(0, first.start() - width)
    end = min(len(flat), first.end() + width)
    snippet = ("…" if start > 0 else "") + flat[start:end] + ("…" if end < len(flat) else "")
    return len(matches), snippet


# ------------------------------------------------------------------
# 약칭 · 제명 변경 내장 사전 (참고용 — 최종 확인은 공식 원문에서)
# ------------------------------------------------------------------
# 키는 공백을 제거한 명칭입니다. 필요하면 아래 사전에 항목을 추가해 사용하세요.
LAW_ALIASES = {
    "국가계약법": "국가를 당사자로 하는 계약에 관한 법률",
    "지방계약법": "지방자치단체를 당사자로 하는 계약에 관한 법률",
    "정보통신망법": "정보통신망 이용촉진 및 정보보호 등에 관한 법률",
    "정보보호산업법": "정보보호산업의 진흥에 관한 법률",
    "클라우드컴퓨팅법": "클라우드컴퓨팅 발전 및 이용자 보호에 관한 법률",
    "공공데이터법": "공공데이터의 제공 및 이용 활성화에 관한 법률",
    "하도급법": "하도급거래 공정화에 관한 법률",
    "신용정보법": "신용정보의 이용 및 보호에 관한 법률",
    "정보공개법": "공공기관의 정보공개에 관한 법률",
    "중대재해처벌법": "중대재해 처벌 등에 관한 법률",
}

# 구 명칭 → (현재 명칭, 비고). '시행령/시행규칙'이 붙은 형태는 자동으로 같이 처리합니다.
KNOWN_RENAMES = {
    "국가정보화기본법": ("지능정보화 기본법", "'국가정보화 기본법'은 2020년 '지능정보화 기본법'으로 제명이 변경된 것으로 알려져 있습니다."),
    "소프트웨어산업진흥법": ("소프트웨어 진흥법", "'소프트웨어산업 진흥법'은 2020년 '소프트웨어 진흥법'으로 제명이 변경된 것으로 알려져 있습니다."),
    "정보화촉진기본법": ("지능정보화 기본법", "'정보화촉진기본법'은 '국가정보화 기본법'을 거쳐 현재 '지능정보화 기본법'으로 이어진 것으로 알려져 있습니다."),
    "공공기관의개인정보보호에관한법률": ("개인정보 보호법", "'공공기관의 개인정보보호에 관한 법률'은 2011년 '개인정보 보호법' 시행으로 통합·폐지된 것으로 알려져 있습니다."),
}

_SUB_SUFFIXES = ("시행령", "시행규칙")


def resolve_alias_or_rename(name):
    """
    약칭 또는 구 명칭이면 {"kind": "alias"|"rename", "target": 현재 정식명칭, "note": 안내문}을 반환.
    해당하지 않으면 None.
    """
    key = normalize_name(name)
    if not key:
        return None
    for table, kind in ((KNOWN_RENAMES, "rename"), (LAW_ALIASES, "alias")):
        for old, value in table.items():
            if key == old or (key.startswith(old) and key[len(old):] in _SUB_SUFFIXES):
                suffix = key[len(old):]
                if kind == "rename":
                    target, note = value
                else:
                    target, note = value, f"'{name.strip()}'은(는) 약칭입니다. 제안요청서에는 정식명칭 표기를 권장합니다."
                if suffix:
                    target = f"{target} {suffix}"
                return {"kind": kind, "target": target, "note": note}
    return None


# ------------------------------------------------------------------
# 시행 예정 개정 선별 / 결과 분류
# ------------------------------------------------------------------
def pick_upcoming(candidates, official_name, today=None):
    """
    시행예정 검색 결과 후보 중 같은 법령이면서 시행일이 오늘 이후인 가장 이른 시행일(date)을 돌려준다.
    API 파라미터 해석이 달라 연혁 목록이 와도 '오늘 이후' 조건 때문에 오탐이 생기지 않는다.
    """
    today = today or today_kst()
    want = normalize_name(official_name)
    dates = []
    for cand in candidates or []:
        if normalize_name(cand.get("name")) != want:
            continue
        d = parse_ymd(cand.get("enforce_date"))
        if d and d > today:
            dates.append(d)
    return min(dates) if dates else None


STATUS_STYLE = {
    "ok":        ("#D1FAE5", "#14532D"),
    "corrected": ("#DBEAFE", "#1E3A8A"),
    "alias":     ("#EDE9FE", "#4C1D95"),
    "renamed":   ("#FFEDD5", "#7C2D12"),
    "mismatch":  ("#FEE2E2", "#7F1D1D"),
    "abolished": ("#FECACA", "#7F1D1D"),
    "notfound":  ("#FEF3C7", "#78350F"),
    "error":     ("#FEF3C7", "#78350F"),
}


def classify(name, r):
    """
    입력 명칭과 조회 결과 r로부터 (상태 라벨, 버킷, 조치 안내)를 정한다.
    검색 실패·명칭 불일치만으로 '폐지'로 단정하지 않는다.
    """
    hint = r.get("hint")
    official = r.get("name") or ""
    err = r.get("error")

    if err:
        if err == "검색결과 없음":
            note = "현재 검색 결과가 없습니다. 폐지로 단정하지 말고 명칭·구분·연혁을 공식 사이트에서 확인하세요."
            if hint:
                note = f"{hint['note']} (조회 명칭: {hint['target']}) " + note
            return "⚠️ 검색결과 없음", "notfound", note
        return "⚠️ 확인필요", "error", "API 또는 응답 처리 오류입니다. 검색 실패만으로 폐지 여부를 판단할 수 없습니다."

    target_name = hint["target"] if hint else name
    name_matches = bool(official) and normalize_name(official) == normalize_name(target_name)
    abbr_matches = bool(r.get("matched_by_abbr"))
    note_tail = ""
    if r.get("upcoming_date"):
        note_tail = f" 시행 예정 개정({format_date(r['upcoming_date'].strftime('%Y%m%d'))} 시행)이 있으니 제안서 반영 여부를 확인하세요."

    if "폐지" in (r.get("change_type") or ""):
        return ("⛔ 폐지 표시", "abolished",
                f"검색 결과의 제개정 구분이 '폐지'입니다. 대체 법령을 공식 원문에서 확인하세요.{note_tail}")

    if hint and name_matches:
        if hint["kind"] == "rename":
            return ("🟠 제명 변경(구 명칭)", "renamed",
                    f"현재 정식명칭: {official}. {hint['note']} 제안요청서 표기 수정을 검토하세요.{note_tail}")
        return ("🟣 약칭 사용", "alias",
                f"정식명칭: {official}. 제안요청서에는 정식명칭 표기를 권장합니다.{note_tail}")

    if abbr_matches:
        return ("🟣 약칭 사용", "alias",
                f"정식명칭: {official}. 입력하신 명칭은 약칭으로 확인됩니다. 정식명칭 표기를 권장합니다.{note_tail}")

    if name_matches and r.get("auto_corrected_from"):
        return ("🔵 명칭 일치(구분 보정)", "corrected",
                f"{r.get('auto_corrected_to')}(으)로 분류되어 확인됨.{note_tail}")

    if name_matches:
        return ("✅ 명칭 일치", "ok",
                f"검색된 정식 명칭과 일치합니다. 시행일·연혁은 원문에서 최종 확인하세요.{note_tail}")

    extra = f" {hint['note']}" if hint else ""
    return ("❗ 명칭 불일치", "mismatch",
            f"개정·명칭 변경·입력 오류 가능성이 있습니다. 불일치만으로 폐지로 판단하지 마세요.{extra}{note_tail}")


def bucket_of(status_label):
    mapping = {
        "✅": "ok", "🔵": "corrected", "🟣": "alias", "🟠": "renamed",
        "❗": "mismatch", "⛔": "abolished",
    }
    for emoji, bucket in mapping.items():
        if str(status_label).startswith(emoji):
            return bucket
    return "notfound"


def row_style(status_label):
    """DataFrame.style.apply용: 상태 라벨에 맞는 행 색상을 돌려준다."""
    bg, fg = STATUS_STYLE.get(bucket_of(status_label), STATUS_STYLE["notfound"])
    return f"background-color: {bg}; color: {fg}"


def classify_article(result):
    """조문 조회 결과를 (상태 라벨, 안내)로 분류한다."""
    if result.get("error"):
        return "⚠️ 확인필요", result["error"]
    content = (result.get("content") or "").strip()
    if not content:
        return "⚠️ 본문 없음", "API 응답에 조문 본문이 없습니다. 공식 원문을 확인하세요."
    body = re.sub(r"^\s*제\s*\d+\s*조(?:의\s*\d+)?\s*(?:\([^)]*\))?\s*", "", content)
    if re.fullmatch(r"[\[\<【]?\s*삭제\s*[\]\>】]?(?:\s*<[^>]*>)?\s*(?:\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.?)?", body):
        return "⛔ 삭제된 조문", "해당 조문은 삭제된 것으로 보입니다. 인용 조문을 공식 원문에서 다시 확인하세요."
    if str(result.get("changed") or "").strip().upper() in {"Y", "예"}:
        return "🟠 변경 표시", "조문 변경 표시가 있습니다. 최근 개정 내용을 확인해 인용이 여전히 유효한지 검토하세요."
    return "✅ 조문 확인", "현행 조문이 조회되었습니다. 인용 취지와 내용이 맞는지는 직접 확인하세요."


# ------------------------------------------------------------------
# 결과 파일 생성
# ------------------------------------------------------------------
def _write_sheet(writer, df, sheet_name):
    df.to_excel(writer, index=False, sheet_name=sheet_name)
    ws = writer.sheets[sheet_name]
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for column_cells in ws.columns:
        max_length = max(len(str(cell.value or "")) for cell in column_cells)
        ws.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 2, 12), 55)
        for cell in column_cells:
            # 문서에서 가져온 문자열이 '=' 로 시작해도 수식으로 실행되지 않게 문자열로 고정
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.data_type = "s"


def excel_bytes_multi(sheets):
    """{시트명: DataFrame} 을 한 개의 엑셀 파일로 만든다."""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            _write_sheet(writer, df, sheet_name[:31])
    return output.getvalue()


def csv_safe(df):
    """CSV를 엑셀로 열 때 수식으로 실행되지 않도록 위험한 첫 글자 앞에 작은따옴표를 붙인다."""
    def fix(v):
        if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + v
        return v
    return df.apply(lambda col: col.map(fix))


def build_summary_df(results_df, generated_at, source_label="", article_df=None):
    """엑셀 첫 시트에 넣을 요약표를 만든다."""
    status_col = "검사 결과"
    counts = results_df[status_col].value_counts().to_dict() if status_col in results_df else {}
    rows = [("생성 일시", generated_at.strftime("%Y-%m-%d %H:%M")),
            ("검사 대상", source_label or "-"),
            ("검사 건수", len(results_df))]
    rows += [(f"  {label}", f"{n}건") for label, n in counts.items()]
    if article_df is not None and len(article_df):
        rows.append(("인용 조문 검증 건수", len(article_df)))
        for label, n in article_df["조문 검증 결과"].value_counts().to_dict().items():
            rows.append((f"  {label}", f"{n}건"))
    rows.append(("유의사항",
                 "참고용 자동 점검 결과입니다. 검색 실패·명칭 불일치만으로 폐지 여부를 단정하지 마시고, "
                 "시행일·개정 연혁·조문 적용 여부는 국가법령정보센터 공식 원문에서 최종 확인하세요."))
    return pd.DataFrame(rows, columns=["항목", "내용"])
