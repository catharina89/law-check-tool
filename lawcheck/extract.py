# -*- coding: utf-8 -*-
"""
lawcheck.extract — 법령명·조문 인용 추출과 정규화
================================================
Streamlit·네트워크에 의존하지 않는 순수 로직만 담는다(단위 테스트 대상).

주요 함수
- extract_law_names(text)        : 문서에서 법령·지침명 추출
- extract_citations(text)        : 「법령명」 제N조 제N항 제N호 형태 인용 추출(항·호·목 포함)
- extract_annex_refs(text)       : 별표·별지 서식 인용 추출
- extract_law_article_pairs(text): (법령명, 조문) 쌍 — 이전 버전과 호환되는 형태
- parse_article_label(text)      : '제10조의2 제3항 제1호' → 구조화
- resolve_alias_or_rename(name)  : 약칭·구 명칭을 정식 명칭으로 해석
"""
from __future__ import annotations

import re

from .config import (
    CHAR_NORMALIZE, KNOWN_ABOLISHED, KNOWN_RENAMES, LAW_ALIASES, LAW_SUFFIXES,
    NOISE_PATTERNS, SHORT_LAW_WHITELIST, SUB_LAW_SUFFIXES,
)

__all__ = [
    "normalize_char", "normalize_space", "normalize_name", "normalize_key",
    "clean_law_name", "looks_like_law", "extract_law_names", "extract_citations",
    "extract_law_article_pairs", "extract_article_refs", "extract_annex_refs",
    "parse_article_label", "article_to_jo_code", "format_article_label",
    "mention_info", "resolve_alias_or_rename", "abolition_hint",
    "guess_gubun", "sub_law_names", "delegation_signals", "count_mentions",
    "split_context",
]

# ------------------------------------------------------------------
# 문자 정규화
# ------------------------------------------------------------------
def normalize_char(text: str) -> str:
    if not text:
        return ""
    for src, dst in CHAR_NORMALIZE.items():
        text = text.replace(src, dst)
    return text


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_char(text or "")).strip()


def normalize_name(text: str) -> str:
    """비교용: 공백과 가운뎃점을 모두 제거."""
    return re.sub(r"[\s·ㆍ‧•・･∙.,]", "", normalize_char(text or ""))


def normalize_key(text: str) -> str:
    """사전 조회용: 괄호·낫표·조문 표기까지 제거한 소문자 키."""
    s = normalize_name(text)
    s = re.sub(r"[「」『』()\[\]{}<>《》〈〉〔〕【】\"']", "", s)
    s = re.sub(r"제\d+조.*$", "", s)
    return s.lower()


_SUB_SUFFIXES = SUB_LAW_SUFFIXES

# ------------------------------------------------------------------
# 법령명 다듬기·판정
# ------------------------------------------------------------------
_NUMBERING_RE = re.compile(r"^\s*(?:[①-⑳]|[0-9]{1,2}[.)]|[가-힣][.)]|[ㅇ□○·▪▫◦\-–—*])\s*")
_ARTICLE_TAIL_RE = re.compile(r"\s*제\s*\d+\s*조.*$", re.S)
_HANG_TAIL_RE = re.compile(r"\s*제\s*\d+\s*항.*$", re.S)
_PAREN_TAIL_RE = re.compile(r"\s*\([^)]*\)\s*$")
_PARTICLE_TAIL_RE = re.compile(r"(및|과|와|등|을|를|은|는|이|가|의|에|에서|으로|로|도|만)$")


def clean_law_name(raw: str) -> str:
    """추출된 문자열에서 번호·조항 인용·괄호 설명·조사를 떼어낸다."""
    if not raw:
        return ""
    s = normalize_space(raw)
    s = _NUMBERING_RE.sub("", s)
    s = _ARTICLE_TAIL_RE.sub("", s)
    s = _HANG_TAIL_RE.sub("", s)
    s = _PAREN_TAIL_RE.sub("", s)
    s = s.strip(" 「」『』<>《》〈〉〔〕【】[]()\"'·,.;:")
    s = _PARTICLE_TAIL_RE.sub("", s).strip()
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


_NOISE_RES = tuple(re.compile(p) for p in NOISE_PATTERNS)
_SENTENCE_HINT_RE = re.compile(r"(평가|추진|수행|운영|관리|적용|산정|작성|선정|제공|구축|검토)\s*(기준|방법|절차)$")


def looks_like_law(name: str) -> bool:
    """법령·지침명처럼 보이는지 판정해 문장 조각과 잡음을 걸러낸다."""
    if not name:
        return False
    s = name.strip()
    if len(s) < 2 or len(s) > 60:
        return False
    if not s.endswith(LAW_SUFFIXES):
        return False
    if re.search(r"제\s*\d+\s*조", s):
        return False
    # '평가 기준 및 방법'처럼 일반 문장의 끝에 붙은 '방법'을 법령명으로 오인하지 않는다
    if s.endswith("방법") or s.endswith("및") or s.endswith("등"):
        return False
    if _SENTENCE_HINT_RE.search(s):
        return False
    if re.search(r"(평가 기준|작성 방법|추진 방법|수행 방법|세부 기준)$", s):
        return False
    if s.count(" ") > 9:
        return False
    for pat in _NOISE_RES:
        if pat.search(s):
            return False
    if s.endswith("법") and len(s) <= 3 and normalize_name(s) not in SHORT_LAW_WHITELIST:
        return False
    return True


# ------------------------------------------------------------------
# 문서에서 법령명 추출
# ------------------------------------------------------------------
_BRACKET_RES = (
    re.compile(r"[「『《〈〔【]([^」』》〉〕】]{2,80})[」』》〉〕】]"),
    re.compile(r"\"([^\"]{2,80}?(?:법|법률|시행령|시행규칙|조례|규칙|규정|지침|고시|훈령|예규))(?:\"[^\"]*)?\""),
    re.compile(r"\(([^()]{2,80}?(?:법|법률|시행령|시행규칙|조례|규칙|규정|지침|고시|훈령|예규))\)"),
)


def extract_law_names(text: str) -> list[str]:
    """
    문서에서 법령·지침명을 추출한다.
    ① 낫표(「」)·따옴표·괄호 안의 명칭을 우선 사용
    ② 낫표가 거의 없는 문서는 줄 단위 목록 형태를 보조로 인정
    공백·가운뎃점 차이만 있는 중복은 하나로 합치고, 처음 나온 순서를 유지한다.
    """
    if not text:
        return []
    flat = normalize_char(text)
    results: list[str] = []
    seen: set[str] = set()

    def add(candidate: str) -> None:
        key = normalize_name(candidate)
        if key and key not in seen:
            seen.add(key)
            results.append(candidate)

    bracket_hits = 0
    for regex in _BRACKET_RES:
        for m in regex.finditer(flat):
            bracket_hits += 1
            c = clean_law_name(m.group(1))
            if looks_like_law(c):
                add(c)

    # 「」 안에 조문까지 들어 있는 경우: 「개인정보 보호법 제29조」
    for m in re.finditer(r"[「『《]([^」』》]{2,80})[」』》]", flat):
        inner = m.group(1)
        art = re.search(r"제\s*\d+\s*조", inner)
        if art:
            c = clean_law_name(inner[:art.start()])
            if looks_like_law(c):
                add(c)

    if bracket_hits < 2:
        for line in flat.split("\n"):
            line = line.strip()
            if not line or len(line) > 70:
                continue
            c = clean_law_name(line)
            if looks_like_law(c):
                add(c)
    return results


def count_mentions(text: str, name: str) -> int:
    if not text or not name:
        return 0
    flat = normalize_space(text)
    chars = [re.escape(ch) for ch in normalize_name(name)]
    if not chars:
        return 0
    return len(list(re.finditer(r"\s*".join(chars), flat)))


def mention_info(text: str, name: str, width: int = 40):
    """문서 안에서 해당 명칭이 나온 횟수와 첫 문맥 발췌."""
    if not text or not name:
        return 0, ""
    flat = normalize_space(text)
    chars = [re.escape(ch) for ch in normalize_name(name)]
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


def split_context(text: str, start: int, end: int, width: int = 120) -> str:
    """인용 위치 주변의 문장을 잘라 낸다."""
    flat = normalize_space(text)
    left = max(0, start - width)
    right = min(len(flat), end + width)
    chunk = flat[left:right]
    # 문장 경계에서 다시 자른다
    m = re.search(r"[.!?。]\s*[^.!?。]{0,%d}$" % width, chunk[: start - left])
    if m:
        chunk = chunk[m.end():]
    m2 = re.search(r"[.!?。]\s", chunk)
    if m2 and m2.start() < len(chunk) - 10:
        chunk = chunk[: m2.start() + 1]
    return chunk.strip()


# ------------------------------------------------------------------
# 조문 표기 파싱
# ------------------------------------------------------------------
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"

_ART_RE = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?")
_ART_PLAIN_RE = re.compile(r"(?<![제\s])(\d{1,4})\s*조(?![문항호])")
_HANG_RE = re.compile(r"\s*제?\s*(\d{1,3})\s*항")
_HANG_CIRCLED_RE = re.compile(r"\s*([%s])" % _CIRCLED)
_HO_RE = re.compile(r"\s*제?\s*(\d{1,3})\s*호")
_HO_ALL_RE = re.compile(r"\s*각\s*호")
_MOK_RE = re.compile(r"\s*([가-힣])\s*목")
_RANGE_RE = re.compile(r"\s*(?:부터|~|∼|-|—|에서)\s*제?\s*(\d{1,4})\s*조(?:\s*의\s*(\d+))?\s*(?:까지)?")


def format_article_label(main, sub=None, hang=None, ho=None, mok=None) -> str:
    out = f"제{int(main)}조"
    if sub:
        out += f"의{int(sub)}"
    if hang not in (None, ""):
        out += str(hang) if str(hang) == "각호" else f"제{int(hang)}항"
    if ho not in (None, ""):
        out += f"제{int(ho)}호" if str(ho).isdigit() else f"{ho}"
    if mok:
        out += f"{mok}목"
    return out


def parse_article_label(text: str) -> dict | None:
    """'제10조의2 제3항 제1호 가목' → {main, sub, hang, ho, mok, label}"""
    if not text:
        return None
    flat = normalize_space(text)
    m = _ART_RE.search(flat) or _ART_PLAIN_RE.search(flat)
    if not m:
        return None
    main = int(m.group(1))
    sub = int(m.group(2)) if (m.lastindex or 0) >= 2 and m.group(2) else None
    rest = flat[m.end():]

    hang = ho = mok = None
    mh = _HANG_RE.match(rest) or _HANG_CIRCLED_RE.match(rest)
    if mh:
        if mh.re is _HANG_CIRCLED_RE:
            hang = _CIRCLED.index(mh.group(1)) + 1
        else:
            hang = int(mh.group(1))
        rest = rest[mh.end():]
    mho = _HO_RE.match(rest)
    if mho:
        ho = int(mho.group(1))
        rest = rest[mho.end():]
    else:
        m_all = _HO_ALL_RE.match(rest)
        if m_all:
            ho = "각호"
            rest = rest[m_all.end():]
    mm = _MOK_RE.match(rest)
    if mm:
        mok = mm.group(1)

    return {
        "main": main, "sub": sub, "hang": hang, "ho": ho, "mok": mok,
        "label": format_article_label(main, sub, hang, ho, mok),
    }


def article_to_jo_code(article_text) -> str:
    """'제2조' / '제10조의2' → 법제처 6자리 JO 코드(000200 / 001002)."""
    if isinstance(article_text, dict):
        main, sub = article_text.get("main"), article_text.get("sub") or 0
    else:
        parsed = parse_article_label(str(article_text))
        if not parsed:
            raise ValueError("조문은 '제2조' 또는 '제10조의2' 형식으로 입력해 주세요.")
        main, sub = parsed["main"], parsed["sub"] or 0
    if main is None or int(main) > 9999 or int(sub) > 99:
        raise ValueError("조문 번호 범위를 확인해 주세요.")
    return f"{int(main):04d}{int(sub):02d}"


# ------------------------------------------------------------------
# 인용(법령 + 조문 + 항·호·목) 추출
# ------------------------------------------------------------------
_LAW_TOKEN = (
    r"[가-힣A-Za-z0-9()·ㆍ,\-–\s]{2,50}?"
    r"(?:시행규칙|시행령|시행세칙|법률|기본법|특별법|특례법|법|조례|규칙|규정|지침|고시|훈령|예규|요령|기준|준칙|세칙)"
)

_CITE_RE = re.compile(
    r"(?:[「『《〈〔【](?P<blaw>[^」』》〉〕】]{2,80})[」』》〉〕】]"
    r"|(?P<same>같은\s*법|동법|동\s*법)"
    r"|(?P<flaw>" + _LAW_TOKEN + r"))"
    r"\s*(?P<sub>시행령|시행규칙|시행세칙)?\s*"
    r"(?:\([^)]{0,40}\))?\s*"
    r"(?:에\s*따른|에서\s*정한|상의|상|의|에\s*의한)?\s*"
    r"(?P<art>제\s*\d{1,4}\s*조(?:\s*의\s*\d{1,2})?)"
)

_STOP_PREFIX = {
    "본", "이", "그", "해당", "위", "동", "우리", "관련", "따라", "의한", "따른",
    "및", "또는", "기타", "각", "제", "사업", "과업", "사업자", "수행", "계약",
    "용역", "근거", "법적", "현행", "관련된", "정한", "규정한", "상기", "다음",
    "아래", "기존", "개정", "신설", "종전",
}
# 문장 앞부분의 용언·접속 표현은 법령명이 아니다.
_VERB_HEAD_RE = re.compile(
    r"^(따른|따라|따르는|의한|의하여|대한|관한|정한|정하는|규정한|규정하는|근거한|근거하는|"
    r"명시한|제시한|위반한|적용한|적용되는|해당되는|관련된|포함한|수행한|체결한|제출한)$"
)
# 주격·주제격 조사로 끝나는 첫 토큰은 명칭의 일부일 수 없다.
# (예: '사업은 개인정보 보호법' / 단, '국가를 당사자로 하는 …'처럼 목적격이 명칭에
#  들어가는 실제 사례가 있어 을/를 및 에/로 류는 건드리지 않는다.)
_TOPIC_END_RE = re.compile(r"(은|는|이|가|께서)$")
_KEEP_HEAD_TOKENS = {"같은", "동", "법", "시행령", "시행규칙"}


def _trim_law_candidate(raw: str) -> str:
    """문장 앞부분이 딸려 온 법령명 후보에서 앞쪽 잡음을 잘라낸다."""
    tokens = normalize_space(raw).split(" ")
    while len(tokens) > 1:
        first = tokens[0]
        if first in _KEEP_HEAD_TOKENS:
            break
        if (first in _STOP_PREFIX
                or _VERB_HEAD_RE.match(first)
                or _TOPIC_END_RE.search(first)):
            tokens.pop(0)
        else:
            break
    if len(tokens) > 9:            # 너무 길면 뒤쪽(실제 명칭)만 남긴다
        tokens = tokens[-9:]
    return " ".join(tokens)


def _parse_tail(tail: str):
    """조문 뒤에 이어지는 항·호·목을 순서대로 읽는다."""
    hang = ho = mok = None
    consumed = 0
    m = _HANG_RE.match(tail) or _HANG_CIRCLED_RE.match(tail)
    if m:
        if m.re is _HANG_CIRCLED_RE:
            hang = _CIRCLED.index(m.group(1)) + 1
        else:
            hang = int(m.group(1))
        consumed = m.end()
        tail = tail[consumed:]
    m = _HO_RE.match(tail)
    if m:
        ho = int(m.group(1))
        consumed += m.end()
        tail = tail[m.end():]
    else:
        m = _HO_ALL_RE.match(tail)
        if m:
            ho = "각호"
            consumed += m.end()
            tail = tail[m.end():]
    m = _MOK_RE.match(tail)
    if m:
        mok = m.group(1)
        consumed += m.end()
    return hang, ho, mok, consumed


def extract_citations(text: str) -> list[dict]:
    """
    문서에서 '법령명 + 조문(+항·호·목)' 인용을 뽑는다.

    반환: [{law, article, main, sub, hang, ho, mok, label, bracketed, context, position}]
    - '같은 법'·'동법'은 직전에 인용된 법령으로 연결한다.
    - '「법」 시행령 제5조'는 시행령 조문으로 취급한다.
    - 낫표 없는 인용도 담되 bracketed=False 로 표시한다.
    """
    if not text:
        return []
    flat = normalize_space(normalize_char(text))
    citations: list[dict] = []
    seen: set[tuple] = set()
    last_law: str | None = None

    for m in _CITE_RE.finditer(flat):
        blaw = m.group("blaw")
        flaw = m.group("flaw")
        if m.group("same"):
            if not last_law:
                continue
            law = last_law
            bracketed = True
        elif blaw is not None:
            inner_art = _ART_RE.search(blaw)
            raw_law = blaw[: inner_art.start()] if inner_art else blaw
            law = clean_law_name(raw_law)
            if not looks_like_law(law):
                continue
            last_law = law
            bracketed = True
        else:
            raw_norm = normalize_name(flaw)
            candidate = clean_law_name(_trim_law_candidate(flaw))
            norm_candidate = normalize_name(candidate)
            if (raw_norm.endswith(("같은법", "동법"))
                    or norm_candidate in ("같은법", "동법")):
                # '및 같은 법'처럼 조응 표현이 앞쪽에 묶여 잡힌 경우
                if not last_law:
                    continue
                law = last_law
                bracketed = True
            else:
                if not looks_like_law(candidate):
                    continue
                law = last_law = candidate
                # 낫표로 감싸인 명칭을 안쪽부터 잡은 경우도 표기는 '낫표 있음'으로 본다
                prev_char = flat[m.start() - 1] if m.start() > 0 else ""
                bracketed = bool(prev_char) and prev_char in "「『《〈〔【"

        sub = (m.group("sub") or "").strip()
        if sub and not law.endswith(sub):
            law = f"{law} {sub}"

        art_m = _ART_RE.match(m.group("art"))
        if not art_m:
            continue
        main = int(art_m.group(1))
        art_sub = int(art_m.group(2)) if art_m.group(2) else None

        # 같은 법 内的 범위 인용: 제5조부터 제7조까지
        tail = flat[m.end(): m.end() + 40]
        range_m = _RANGE_RE.match(tail)
        targets = [(main, art_sub)]
        if range_m:
            end_main = int(range_m.group(1))
            end_sub = int(range_m.group(2)) if range_m.group(2) else None
            if main < end_main <= main + 200:
                targets = [(n, art_sub if n == main else None) for n in range(main, end_main + 1)]
                tail = tail[range_m.end():]
                _ = end_sub

        hang, ho, mok, _used = _parse_tail(tail)
        for idx, (t_main, t_sub) in enumerate(targets):
            use_hang = hang if idx == 0 or len(targets) == 1 else None
            label = format_article_label(t_main, t_sub, use_hang, ho, mok)
            key = (normalize_name(law), label)
            if key in seen:
                continue
            seen.add(key)
            citations.append({
                "law": law,
                "article": f"제{t_main}조" + (f"의{t_sub}" if t_sub else ""),
                "main": t_main,
                "sub": t_sub,
                "hang": use_hang,
                "ho": ho,
                "mok": mok,
                "label": label,
                "bracketed": bracketed,
                "position": m.start(),
                "context": split_context(text, m.start(), m.end()),
            })
    return citations


def extract_law_article_pairs(text: str) -> list[dict]:
    """이전 버전 호환: [{law, article, context}]"""
    return [
        {"law": c["law"], "article": c["article"], "context": c["context"]}
        for c in extract_citations(text)
    ]


def extract_article_refs(text: str) -> list[str]:
    """본문에서 조문 표기만 추출(항·호 포함, 중복 제거)."""
    if not text:
        return []
    flat = normalize_space(normalize_char(text))
    found = []
    for m in re.finditer(r"제\s*\d{1,4}\s*조(?:\s*의\s*\d{1,2})?(?:\s*제?\s*\d{1,3}\s*항)?(?:\s*제?\s*\d{1,3}\s*호)?", flat):
        label = re.sub(r"\s+", "", m.group())
        if label not in found:
            found.append(label)
    return found


# ------------------------------------------------------------------
# 별표·별지 서식 인용
# ------------------------------------------------------------------
_ANNEX_RE = re.compile(
    r"(?:\[|【|〈|\(|<)?\s*(?P<kind>별표|별지)\s*(?:제\s*)?"
    r"(?P<main>\d{1,3})\s*(?:호)?(?:\s*의\s*(?P<sub>\d{1,2}))?\s*(?:서식)?\s*(?:\]|】|〉|\)|>)?"
)


def extract_annex_refs(text: str) -> list[dict]:
    """'별표 3', '별표 3의2', '별지 제1호 서식' 인용을 뽑는다."""
    if not text:
        return []
    flat = normalize_space(normalize_char(text))
    out, seen = [], set()
    for m in _ANNEX_RE.finditer(flat):
        kind = m.group("kind")
        main = int(m.group("main"))
        sub = int(m.group("sub")) if m.group("sub") else None
        label = f"{kind} {main}" + (f"의{sub}" if sub else "")
        if (kind, main, sub) in seen:
            continue
        seen.add((kind, main, sub))
        # 같은 문장 안에서 앞에 나온 법령명을 붙인다(문장 경계를 넘지 않는다)
        law = None
        prefix = flat[max(0, m.start() - 200): m.start()]
        boundaries = [x.end() for x in re.finditer(r"[.!?。]\s", prefix)]
        if boundaries:
            prefix = prefix[boundaries[-1]:]
        cands = re.findall(r"[「『《]([^」』》]{2,60})[」』》]", prefix)
        if cands:
            law = clean_law_name(cands[-1])
            if not looks_like_law(law):
                law = None
        out.append({
            "law": law or "",
            "kind": kind,
            "number": str(main) + (f"의{sub}" if sub else ""),
            "label": label,
            "context": split_context(text, m.start(), m.end()),
        })
    return out


# ------------------------------------------------------------------
# 약칭 · 제명 변경 · 폐지
# ------------------------------------------------------------------
def _iter_dict(name: str):
    key = normalize_key(name)
    if not key:
        return None
    for table, kind in ((KNOWN_RENAMES, "rename"), (LAW_ALIASES, "alias")):
        for old, value in table.items():
            old_key = normalize_key(old)
            if not old_key:
                continue
            if key == old_key or (key.startswith(old_key) and key[len(old_key):] in _SUB_SUFFIXES):
                suffix = key[len(old_key):]
                if kind == "rename":
                    target, note = value
                else:
                    target = value
                    note = f"'{name.strip()}'은(는) 약칭입니다. 제안요청서에는 정식명칭 표기를 권장합니다."
                if suffix:
                    target = f"{target} {suffix}"
                return {"kind": kind, "target": target, "note": note, "source": old}
    return None


def resolve_alias_or_rename(name: str):
    """약칭·구 명칭이면 {'kind','target','note','source'}, 아니면 None."""
    hint = _iter_dict(name)
    if not hint:
        return None
    # 사전값이 이미 입력과 같은 명칭이면(공백 제거 후 동일) 안내할 것이 없다
    if normalize_name(hint["target"]) == normalize_name(name):
        return None
    return hint


def abolition_hint(name: str):
    """폐지·통합이 알려진 구법령이면 안내문을 돌려준다."""
    key = normalize_key(name)
    for old, note in KNOWN_ABOLISHED.items():
        if key == normalize_key(old):
            return {"old": old, "note": note}
    return None


# ------------------------------------------------------------------
# 구분 추정 · 하위법령 이름 · 위임 신호
# ------------------------------------------------------------------
_ORDINANCE_RE = re.compile(r"(특별시|광역시|특별자치시|특별자치도|도|시|군|구)\s+[가-힣]+\s*(조례|규칙)")
_ADMIN_RE = re.compile(r"(훈령|예규|고시|지침|내규|세칙|기준|요령|규정집)")


def guess_gubun(name: str) -> str:
    """법령명 표기로 구분(법령/행정규칙/자치법규)을 추정한다."""
    s = name or ""
    if "조례" in s or _ORDINANCE_RE.search(s):
        return "자치법규"
    if "시행령" in s or "시행규칙" in s:
        return "법령"
    if _ADMIN_RE.search(s):
        return "행정규칙"
    return "법령"


def sub_law_names(law_name: str) -> dict[str, str]:
    """
    상·하위법령 이름을 만든다.
    '○○법' → {'시행령': '○○법 시행령', '시행규칙': '○○법 시행규칙'}
    '○○법 시행령' → {'법률': '○○법', '시행규칙': '○○법 시행규칙'}
    """
    base = clean_law_name(law_name)
    if not base:
        return {}
    out: dict[str, str] = {}
    if base.endswith("시행령"):
        parent = base[: -len("시행령")].strip()
        if parent:
            out["법률"] = parent
            out["시행규칙"] = f"{parent} 시행규칙"
        return out
    if base.endswith("시행규칙"):
        parent = base[: -len("시행규칙")].strip()
        if parent.endswith("시행령"):
            parent = parent[: -len("시행령")].strip()
        if parent:
            out["법률"] = parent
        return out
    out["시행령"] = f"{base} 시행령"
    out["시행규칙"] = f"{base} 시행규칙"
    return out


_DELEGATION_RES = {
    "시행령": re.compile(r"대통령령"),
    "시행규칙": re.compile(r"(총리령|부령)"),
    "조례": re.compile(r"조례로\s*정"),
}


def delegation_signals(article_text: str) -> list[str]:
    """조문 본문에서 하위법령 위임 표현을 찾는다."""
    if not article_text:
        return []
    return [kind for kind, pat in _DELEGATION_RES.items() if pat.search(article_text)]
