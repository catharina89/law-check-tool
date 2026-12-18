# -*- coding: utf-8 -*-
"""
lawcheck.xmlparse — 법제처 Open API XML 응답 파서 (관용적)
=========================================================
태그 스키마가 target마다 조금씩 다르고 API 개정으로 이름이 바뀔 수 있어,
'로컬 태그 이름'을 기준으로 찾아 읽는다. 구조를 못 알아보면 원문 텍스트를
그대로 돌려주어 화면에서 원문 확인이 가능하게 한다.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .utils import format_date, parse_ymd, safe_int


# ------------------------------------------------------------------
# 저수준 유틸
# ------------------------------------------------------------------
def local(tag) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.split("}")[-1]


_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def parse_xml(text: str):
    """문자열 → Element. XML 선언·제어문자를 정리한 뒤 파싱한다."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    body = (text or "").strip()
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", body)
    body = _INVALID_XML.sub("", body)
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        # 흔한 문제(닫히지 않은 태그, 잘못된 entity)를 한 번 더 시도
        try:
            return ET.fromstring(body.replace("&nbsp;", " "))
        except ET.ParseError:
            return None


def iter_local(root, names) -> list:
    wanted = {n.lower() for n in names}
    return [e for e in root.iter() if local(e.tag).lower() in wanted]


def first_local(root, names):
    wanted = {n.lower() for n in names}
    for e in root.iter():
        if local(e.tag).lower() in wanted:
            return e
    return None


def text_of(elem) -> str:
    if elem is None:
        return ""
    return re.sub(r"\s+", " ", "".join(elem.itertext())).strip()


def child_text(elem, names: str | tuple[str, ...], default: str = "") -> str:
    if elem is None:
        return default
    names = (names,) if isinstance(names, str) else names
    wanted = {n.lower() for n in names}
    for sub in elem:
        if local(sub.tag).lower() in wanted:
            t = re.sub(r"\s+", " ", "".join(sub.itertext())).strip()
            if t:
                return t
    return default


def scalar_fields(elem, depth: int = 1) -> dict:
    """직계 자식 중 값이 있는 태그를 dict로 모은다(스키마를 모를 때 사용)."""
    out: dict[str, str] = {}
    if elem is None:
        return out
    for sub in list(elem):
        t = re.sub(r"\s+", " ", "".join(sub.itertext())).strip()
        if t and len(list(sub)) <= depth:
            out[local(sub.tag)] = t
    return out


def envelope(text: str) -> dict:
    """응답 봉투(result/msg/totalCnt)를 읽는다."""
    root = parse_xml(text)
    info = {"result": "", "msg": "", "total_count": None}
    if root is None:
        return info
    for tag in ("result", "msg", "resultCode", "resultMsg", "totalCnt"):
        node = first_local(root, [tag])
        if node is not None:
            info["result" if tag.startswith("result") else tag] = text_of(node)
    if info.get("totalCnt"):
        info["total_count"] = safe_int(info.pop("totalCnt"))
    return info


def plain_text(root_or_text) -> str:
    """XML에서 사람이 읽을 텍스트만 뽑는다(원문 표시 폴백)."""
    root = root_or_text if hasattr(root_or_text, "iter") else parse_xml(root_or_text)
    if root is None:
        return str(root_or_text or "")
    lines = []
    for e in root.iter():
        if len(list(e)) == 0:
            t = (e.text or "").strip()
            if t:
                lines.append(t)
    return "\n".join(lines)


# ------------------------------------------------------------------
# 검색 결과(lawSearch.do)
# ------------------------------------------------------------------
NAME_TAGS = ("법령명한글", "법령명_한글", "행정규칙명", "자치법규명", "법령명", "신구법명",
             "별표명", "별표제목", "약칭명", "법령약칭명", "조문내용", "제목", "자료명")
ITEM_TAGS = ("law", "eflaw", "admrul", "ordin", "oldandnew", "licbyl", "admbyl", "ordinbyl",
             "lsabrv", "datdel", "lsdelegated", "thdcmp", "item", "row", "lawlist")

_FIELD_ALIASES = {
    "name": ("법령명한글", "법령명_한글", "행정규칙명", "자치법규명", "법령명", "신구법명", "별표명", "약칭명", "법령약칭명"),
    "law_id": ("법령ID", "법령id", "행정규칙ID", "자치법규ID"),
    "mst": ("법령일련번호", "법령키", "행정규칙일련번호", "자치법규일련번호"),
    "abbr": ("법령약칭명", "약칭명", "약칭"),
    "change_type": ("제개정구분명", "제개정구분"),
    "proclaim_date": ("공포일자", "발령일자"),
    "enforce_date": ("시행일자",),
    "dept": ("소관부처명", "소관부처"),
    "url": ("법령상세링크", "행정규칙상세링크", "자치법규상세링크", "상세링크"),
    "law_type": ("법령구분명", "법종구분", "법종구분명"),
    "history_code": ("현행연혁코드", "현행연혁구분"),
    "proclaim_no": ("공포번호", "발령번호"),
}


def _read_item(elem) -> dict:
    item = {}
    for key, names in _FIELD_ALIASES.items():
        item[key] = child_text(elem, names, "")
    item["raw"] = scalar_fields(elem)
    if not item["name"]:
        for tag in NAME_TAGS:
            node = first_local(elem, [tag])
            if node is not None and text_of(node):
                item["name"] = text_of(node)
                break
    return item


def _candidate_items(root) -> list:
    """검색 결과 항목으로 보이는 요소를 고른다."""
    items = []
    wanted = set(ITEM_TAGS)
    for e in root.iter():
        if e is root:
            continue
        if local(e.tag).lower() in wanted and len(list(e)) >= 2:
            items.append(e)
    if items:
        return items
    # 태그 이름이 다르면 '이름 필드 + 날짜 필드' 조합으로 추정
    for e in list(root):
        fields = {local(c.tag) for c in list(e)}
        if fields & {"법령명한글", "법령명", "행정규칙명", "자치규칙명", "자치법규명"}:
            items.append(e)
    return items


def parse_search(text: str, target: str = "law") -> dict:
    """
    lawSearch.do 응답 → {total_count, items, error, raw_text}
    items 각 항목: name, law_id, mst, abbr, change_type, proclaim_date, enforce_date,
                   dept, url, law_type, history_code, raw(모든 필드)
    """
    root = parse_xml(text)
    if root is None:
        return {"total_count": 0, "items": [], "error": "XML 응답을 해석하지 못했습니다.", "raw_text": text[:2000]}

    env = envelope(text)
    total = env.get("total_count")
    items = [_read_item(e) for e in _candidate_items(root)]
    items = [it for it in items if it.get("name")]
    for it in items:
        it["target"] = target
        it["enforce_ymd"] = parse_ymd(it.get("enforce_date"))
        if not it.get("law_type"):
            it["law_type"] = {"law": "법령", "eflaw": "법령", "admrul": "행정규칙", "ordin": "자치법규"}.get(target, "")

    if not items:
        msg = env.get("result") or env.get("msg") or ""
        if total == 0 or "없" in msg:
            return {"total_count": 0, "items": [], "error": "검색결과 없음", "raw_text": text[:2000]}
        return {"total_count": total or 0, "items": [], "error": "검색 결과 구조를 해석하지 못했습니다.",
                "raw_text": text[:2000]}

    return {"total_count": total if total is not None else len(items), "items": items,
            "error": None, "raw_text": ""}


def parse_generic_list(text: str, target: str = "") -> dict:
    """약칭·삭제데이터·별표·연혁·위임법령 등 목록형 응답을 관용적으로 읽는다."""
    root = parse_xml(text)
    if root is None:
        return {"items": [], "error": "XML 응답을 해석하지 못했습니다.", "raw_text": text[:2000]}
    env = envelope(text)
    items = []
    for e in root:
        kids = list(e)
        if len(kids) < 1:
            continue
        fields = scalar_fields(e)
        if not fields:
            continue
        # 봉투 필드는 제외
        if set(fields) <= {"totalCnt", "page", "numOfRows", "resultCode", "resultMsg", "키워드", "section"}:
            continue
        name = ""
        for key in ("법령명한글", "법령명", "행정규칙명", "자치법규명", "별표명", "별표제목", "약칭명",
                    "법령약칭명", "위임법령명", "위임행정규칙명", "제목", "신구법명"):
            if fields.get(key):
                name = fields[key]
                break
        items.append({"name": name, "fields": fields, "target": target})
    if not items:
        return {"items": [], "error": env.get("result") or "목록을 찾지 못했습니다.", "raw_text": text[:2000]}
    return {"items": items, "error": None, "raw_text": "", "total_count": env.get("total_count")}


# ------------------------------------------------------------------
# 법령 본문(lawService.do target=law/eflaw/lawjosub)
# ------------------------------------------------------------------
_HANG_TAGS = ("항", "항단위")
_HO_TAGS = ("호", "호단위")
_MOK_TAGS = ("목", "목단위")


def _article_no(elem) -> tuple[int, int]:
    main = safe_int(child_text(elem, ("조문번호",)), -1)
    sub = safe_int(child_text(elem, ("조문가지번호",)), 0)
    return main, sub


def _parse_mok(elem) -> dict:
    return {
        "no": child_text(elem, ("목번호",)),
        "text": child_text(elem, ("목내용",)),
    }


def _parse_ho(elem) -> dict:
    return {
        "no": child_text(elem, ("호번호",)),
        "text": child_text(elem, ("호내용",)),
        "mok": [_parse_mok(m) for m in _children_local(elem, _MOK_TAGS)],
    }


def _parse_hang(elem) -> dict:
    return {
        "no": child_text(elem, ("항번호",)),
        "text": child_text(elem, ("항내용",)),
        "ho": [_parse_ho(h) for h in _children_local(elem, _HO_TAGS)],
        "mok": [_parse_mok(m) for m in _children_local(elem, _MOK_TAGS)],
    }


def _children_local(elem, names) -> list:
    wanted = {n.lower() for n in names}
    return [c for c in list(elem) if local(c.tag).lower() in wanted]


def parse_article(elem) -> dict:
    main, sub = _article_no(elem)
    content = child_text(elem, ("조문내용",))
    title = child_text(elem, ("조문제목",))
    hang = [_parse_hang(h) for h in _children_local(elem, _HANG_TAGS)]
    art = {
        "main": main,
        "sub": sub,
        "no": f"제{main}조" + (f"의{sub}" if sub else ""),
        "title": title,
        "content": content,
        "effective_date": child_text(elem, ("조문시행일자",)),
        "changed": child_text(elem, ("조문변경여부",)),
        "revision_type": child_text(elem, ("조문제개정유형",)),
        "hang": hang,
        "deleted": False,
    }
    art["text"] = flatten_article_text(art)
    art["deleted"] = is_deleted_article(art)
    return art


_DELETE_RE = re.compile(
    r"^(?:제\s*\d+\s*조(?:의\s*\d+)?\s*)?(?:\([^)]*\))?\s*[\[【]?\s*삭\s*제\s*[\]】]?"
    r"(?:\s*<[^>]*>)?\s*(?:\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.?)?\s*$"
)


def is_deleted_article(article: dict) -> bool:
    body = (article.get("content") or "").strip()
    if not body and not article.get("hang"):
        return False
    probe = re.sub(r"^제\s*\d+조(?:의\d+)?\s*", "", body)
    return bool(_DELETE_RE.match(probe.strip())) or body.strip() in ("삭제", "<삭제>")


def flatten_article_text(article: dict) -> str:
    """조문 구조를 화면·리포트용 텍스트로 편다(항·호·목 포함)."""
    parts = []
    if article.get("content"):
        parts.append(article["content"])
    for h in article.get("hang") or []:
        label = f"제{h['no']}항" if str(h.get("no", "")).isdigit() else f"{h.get('no','')}항"
        text = h.get("text") or ""
        parts.append(f"{label} {text}".strip() if text else label)
        for ho in h.get("ho") or []:
            ho_label = f"제{ho['no']}호" if str(ho.get("no", "")).isdigit() else f"{ho.get('no','')}호"
            parts.append(f"  {ho_label} {ho.get('text','')}".rstrip())
            for mk in ho.get("mok") or []:
                parts.append(f"    {mk.get('no','')}목 {mk.get('text','')}".rstrip())
        for mk in h.get("mok") or []:
            parts.append(f"  {mk.get('no','')}목 {mk.get('text','')}".rstrip())
    return "\n".join(p for p in parts if p).strip()


def parse_law_body(text: str) -> dict:
    """법령 본문 응답 → {basic, articles, addenda, annexes, raw_text, error}"""
    root = parse_xml(text)
    if root is None:
        return {"basic": {}, "articles": [], "addenda": [], "annexes": [],
                "error": "XML 응답을 해석하지 못했습니다.", "raw_text": text[:3000]}

    basic_elem = first_local(root, ["기본정보"])
    basic = scalar_fields(basic_elem) if basic_elem is not None else {}

    article_elems = iter_local(root, ["조문단위"])
    if not article_elems:
        # 조문단위가 없으면 '조문번호'를 직계 자식으로 가진 요소를 찾는다
        article_elems = [e for e in root.iter() if child_text(e, ("조문번호",)) and len(list(e)) >= 1
                         and local(e.tag).lower() not in ("조문", "조문단위")]

    articles = [parse_article(e) for e in article_elems]
    articles = [a for a in articles if a["main"] > 0]
    articles.sort(key=lambda a: (a["main"], a["sub"] or 0))

    addenda = []
    for e in iter_local(root, ["부칙단위"]):
        addenda.append({
            "proclaim_date": child_text(e, ("부칙공포일자",)),
            "proclaim_no": child_text(e, ("부칙공포번호",)),
            "text": child_text(e, ("부칙내용",)),
        })

    annexes = []
    for e in iter_local(root, ["별표단위"]):
        annexes.append({
            "no": child_text(e, ("별표번호",)),
            "sub_no": child_text(e, ("별표가지번호",)),
            "kind": child_text(e, ("별표구분",)),
            "title": child_text(e, ("별표제목", "별표제목문자열")),
            "text": child_text(e, ("별표내용",)),
            "file": child_text(e, ("별표서식파일링크", "별표HWP 파일명")),
            "effective_date": child_text(e, ("별표시행일자",)),
        })

    law_name = (basic.get("법령명_한글") or basic.get("법령명한글") or basic.get("법령명") or "")
    if not articles and not basic:
        return {"basic": {}, "articles": [], "addenda": [], "annexes": [],
                "error": "법령 본문 구조를 해석하지 못했습니다.", "raw_text": plain_text(root)[:3000]}

    return {
        "basic": basic,
        "law_name": law_name,
        "articles": articles,
        "addenda": addenda,
        "annexes": annexes,
        "error": None,
        "raw_text": "",
    }


def find_article(articles: list[dict], main: int, sub: int = 0) -> dict | None:
    for a in articles or []:
        if a.get("main") == main and (a.get("sub") or 0) == (sub or 0):
            return a
    return None


# ------------------------------------------------------------------
# 3단비교(thdCmp) / 신구법(oldAndNew)
# ------------------------------------------------------------------
def parse_three_tier(text: str) -> dict:
    """위임·인용 3단비교 응답을 관용적으로 읽는다."""
    root = parse_xml(text)
    if root is None:
        return {"rows": [], "error": "XML 응답을 해석하지 못했습니다.", "raw_text": text[:3000]}

    basic = scalar_fields(first_local(root, ["기본정보"])) if first_local(root, ["기본정보"]) is not None else {}
    law_nodes = iter_local(root, ["법률조문", "법령조문", "기준법조문"])
    rows = []
    for node in law_nodes:
        label_no = safe_int(child_text(node, ("조번호",)), -1)
        sub_no = safe_int(child_text(node, ("조가지번호",)), 0)
        if label_no < 0:
            label_no = safe_int(child_text(node, ("조문번호",)), -1)
        if label_no < 0:
            continue
        row = {
            "article": f"제{label_no}조" + (f"의{sub_no}" if sub_no else ""),
            "title": child_text(node, ("조제목", "조문제목")),
            "law_text": child_text(node, ("조내용", "조문내용")),
            "decree_text": "",
            "rule_text": "",
            "admin_rule": "",
        }
        # 시행령·시행규칙 조문은 같은 노드의 하위 또는 형제에 붙는다
        for container in (node, node.getparent() if hasattr(node, "getparent") else None):
            if container is None:
                continue
            if not row["decree_text"]:
                d = first_local(container, ["시행령조문", "하위시행령조문"])
                if d is not None:
                    row["decree_text"] = text_of(d)
            if not row["rule_text"]:
                r = first_local(container, ["시행규칙조문", "하위시행규칙조문"])
                if r is not None:
                    row["rule_text"] = text_of(r)
            if not row["admin_rule"]:
                a = first_local(container, ["위임행정규칙"])
                if a is not None:
                    row["admin_rule"] = text_of(a)
        rows.append(row)

    if not rows:
        # 조문 단위 태그가 다르면 '조번호'를 가진 요소를 모두 모아 본다
        for e in root.iter():
            no = safe_int(child_text(e, ("조번호",)), -1)
            if no > 0:
                rows.append({
                    "article": f"제{no}조",
                    "title": child_text(e, ("조제목", "조문제목")),
                    "law_text": child_text(e, ("조내용",)),
                    "decree_text": text_of(first_local(e, ["시행령조문"])),
                    "rule_text": text_of(first_local(e, ["시행규칙조문"])),
                    "admin_rule": "",
                })
        # 중복 제거
        seen, uniq = set(), []
        for r in rows:
            key = (r["article"], r["law_text"][:40])
            if key not in seen:
                seen.add(key)
                uniq.append(r)
        rows = uniq

    if not rows:
        return {"rows": [], "basic": basic, "error": "3단비교 자료가 없거나 구조를 해석하지 못했습니다.",
                "raw_text": plain_text(root)[:3000]}
    return {"rows": rows, "basic": basic, "error": None, "raw_text": ""}


def parse_old_new(text: str) -> dict:
    """신구법 대조 응답 → {pairs: [{no, old, new}], basic, error, raw_text}"""
    root = parse_xml(text)
    if root is None:
        return {"pairs": [], "error": "XML 응답을 해석하지 못했습니다.", "raw_text": text[:3000]}

    basic_elem = first_local(root, ["구조문_기본정보", "기본정보"])
    basic = scalar_fields(basic_elem) if basic_elem is not None else {}

    # 문서 순서대로 구조문목록(구) → 신조문목록(신)을 구분해 담는다
    buckets = {"old": [], "new": []}
    current = "old"
    for e in root.iter():
        name = local(e.tag).lower()
        if name in ("신조문목록", "신조문_목록"):
            current = "new"
            continue
        if name in ("구조문목록", "구조문_목록"):
            current = "old"
            continue
        if name in ("조문", "조문단위"):
            no = child_text(e, ("조문번호", "조번호"))
            content = child_text(e, ("조문내용", "조내용"))
            if no or content:
                buckets[current].append({
                    "no": safe_int(no, 0),
                    "text": content or text_of(e),
                })

    old = buckets["old"]
    new = buckets["new"]
    pairs = []
    if old or new:
        by_no_new = {int(c["no"]): c["text"] for c in new if c["no"]}
        by_no_old = {int(c["no"]): c["text"] for c in old if c["no"]}
        for no in sorted(set(by_no_old) | set(by_no_new)):
            o, n = by_no_old.get(no, ""), by_no_new.get(no, "")
            if o == n:
                continue
            pairs.append({
                "no": f"제{no}조" if no else "",
                "old": o,
                "new": n,
            })
        if not pairs:  # 번호를 못 읽으면 순서대로 맞춘다
            for i in range(max(len(old), len(new))):
                o = old[i]["text"] if i < len(old) else ""
                n = new[i]["text"] if i < len(new) else ""
                if o != n:
                    pairs.append({"no": "", "old": o, "new": n})

    if not pairs:
        return {"pairs": [], "basic": basic,
                "error": "신구법 대조 자료가 없거나 구조를 해석하지 못했습니다.",
                "raw_text": plain_text(root)[:3000]}
    return {"pairs": pairs, "basic": basic, "error": None, "raw_text": ""}


# ------------------------------------------------------------------
# 조문 단건(lawjosub)
# ------------------------------------------------------------------
def parse_article_lookup(text: str) -> dict:
    """조문 단건 조회 응답 → {article, basic, error, raw_text}"""
    root = parse_xml(text)
    if root is None:
        return {"article": None, "basic": {}, "error": "XML 응답을 해석하지 못했습니다.", "raw_text": text[:2000]}

    body = parse_law_body(text)
    if body.get("articles"):
        return {"article": body["articles"][0], "articles": body["articles"],
                "basic": body["basic"], "error": None, "raw_text": ""}

    # 조문단위가 없으면 '조문번호'를 가진 첫 요소를 조문으로 본다
    for e in root.iter():
        if child_text(e, ("조문번호",)) and child_text(e, ("조문내용", "항내용")):
            art = parse_article(e)
            if art["main"] > 0:
                return {"article": art, "articles": [art], "basic": {}, "error": None, "raw_text": ""}

    env = envelope(text)
    return {"article": None, "articles": [], "basic": {},
            "error": env.get("result") or "해당 조문을 확인하지 못했습니다.",
            "raw_text": plain_text(root)[:2000]}


def article_summary_line(article: dict) -> str:
    """'제29조(안전성 확보조치) 2026.01.01 시행' 형태의 한 줄 요약."""
    if not article:
        return ""
    head = article.get("no", "")
    if article.get("title"):
        head += f"({article['title']})"
    if article.get("effective_date"):
        head += f" {format_date(article['effective_date'])} 시행"
    return head
