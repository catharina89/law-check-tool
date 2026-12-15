# -*- coding: utf-8 -*-
"""
lawcheck.verify — 법령·조문 검증 로직
=====================================
API 응답을 '검사 결과'로 바꾸는 규칙을 한 곳에 모은다.
Streamlit에 의존하지 않으므로 단위 테스트에서 가짜 API로 그대로 검증할 수 있다.
"""
from __future__ import annotations

import difflib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from .api import LawApi
from .config import ALL_TARGETS, TARGET_LABELS
from .extract import (
    abolition_hint, clean_law_name, delegation_signals, format_article_label,
    normalize_name, parse_article_label, resolve_alias_or_rename, sub_law_names,
)
from .httpclient import ApiError
from .utils import d_day, format_date, parse_ymd, today_kst, truncate

# ------------------------------------------------------------------
# 결과 컨테이너
# ------------------------------------------------------------------
@dataclass
class NameCheck:
    input_name: str
    gubun: str = "법령"
    status: str = "error"                 # bucket 코드
    label: str = "확인 필요"
    note: str = ""
    official_name: str = ""
    law_id: str = ""
    mst: str = ""
    change_type: str = ""
    proclaim_date: str = ""
    enforce_date: str = ""
    dept: str = ""
    url: str = ""
    law_type: str = ""
    matched_target: str = ""
    corrected_from: str = ""
    corrected_to: str = ""
    matched_by_abbr: bool = False
    hint: dict | None = None
    suggestions: list = field(default_factory=list)
    upcoming: list = field(default_factory=list)
    mentions: int = 0
    context: str = ""
    error: str = ""
    source: str = ""

    @property
    def status_text(self) -> str:
        return self.label

    @property
    def needs_action(self) -> bool:
        return self.status in ("mismatch", "abolished", "notfound", "error")

    @property
    def is_ok(self) -> bool:
        return self.status in ("ok", "corrected", "alias", "renamed")

    @property
    def upcoming_earliest(self):
        if not self.upcoming:
            return None
        dates = [parse_ymd(u.get("enforce_date")) for u in self.upcoming]
        dates = [d for d in dates if d]
        return min(dates) if dates else None

    def to_row(self) -> dict:
        earliest = self.upcoming_earliest
        upcoming_cell = ""
        if self.upcoming:
            upcoming_cell = format_date(earliest) if earliest else ""
            if len(self.upcoming) > 1:
                upcoming_cell += f" 외 {len(self.upcoming) - 1}건"
            if earliest:
                dd = d_day(earliest)
                if dd is not None and dd >= 0:
                    upcoming_cell += f" (D-{dd})"
        row = {
            "입력 명칭": self.input_name,
            "입력 구분": self.gubun,
            "검사 결과": self.label,
            "상태": self.status,
            "검색된 정식명칭": self.official_name,
            "최근 제개정": self.change_type,
            "공포일자": format_date(self.proclaim_date),
            "최신 시행일자": format_date(self.enforce_date),
            "시행 예정 개정": upcoming_cell,
            "소관부처": self.dept,
            "문서 내 언급": self.mentions or "",
            "조치 안내": self.note,
            "공식 원문": self.url,
            "문맥 발췌": self.context,
        }
        if self.suggestions:
            row["유사 검색 후보"] = " / ".join(self.suggestions[:5])
        return row


@dataclass
class ArticleCheck:
    law_input: str
    article_input: str
    status: str = "error"
    label: str = "확인 필요"
    note: str = ""
    official_name: str = ""
    law_id: str = ""
    mst: str = ""
    article_no: str = ""
    title: str = ""
    effective_date: str = ""
    changed: str = ""
    text: str = ""
    hang_verified: str = ""
    matched_text: str = ""
    context: str = ""
    url: str = ""
    error: str = ""

    @property
    def is_problem(self) -> bool:
        return self.status in ("deleted", "mismatch", "nohit", "error")

    def to_row(self) -> dict:
        return {
            "법령명(문서)": self.law_input,
            "조문(문서)": self.article_input,
            "조문 검증 결과": self.label,
            "상태": self.status,
            "정식 법령명": self.official_name,
            "조문": self.article_no,
            "조문 제목": self.title,
            "조문 시행일자": format_date(self.effective_date),
            "조문 변경 표시": self.changed,
            "항·호 확인": self.hang_verified,
            "인용 항·호 내용": truncate(self.matched_text, 200),
            "조문 내용": truncate(self.text, 300),
            "안내": self.note,
            "문서 속 문맥": truncate(self.context, 160),
            "공식 원문": self.url,
        }


# ------------------------------------------------------------------
# 명칭 검증
# ------------------------------------------------------------------
def _exact_match(items: list[dict], wanted: str) -> dict | None:
    want = normalize_name(wanted)
    if not want:
        return None
    for item in items:
        if normalize_name(item.get("name")) == want:
            return item
    for item in items:
        abbr = item.get("abbr") or ""
        if abbr and normalize_name(abbr) == want:
            return item
    return None


def _suggestions(query: str, items: list[dict], limit: int = 5) -> list[str]:
    names = [i.get("name", "") for i in items if i.get("name")]
    if not names:
        return []
    close = difflib.get_close_matches(query, names, n=limit, cutoff=0.45)
    if not close:
        scored = sorted(
            ((difflib.SequenceMatcher(None, normalize_name(query), normalize_name(n)).ratio(), n) for n in names),
            reverse=True,
        )
        close = [n for score, n in scored[:limit] if score > 0.25]
    return close


def _upcoming_items(api: LawApi, name: str, lid: str | None) -> list[dict]:
    """시행 예정(미시행) 개정을 시행일 오름차순으로 모은다."""
    try:
        res = api.search_upcoming(name, lid=lid)
    except ApiError:
        return []
    today = today_kst()
    out = []
    for item in res.items:
        d = item.get("enforce_ymd")
        if d and d > today:
            out.append(item)
    # 같은 시행일·같은 공포번호 중복 제거
    seen, uniq = set(), []
    for item in sorted(out, key=lambda x: (x.get("enforce_ymd") or today, x.get("proclaim_date") or "")):
        key = (item.get("enforce_date"), item.get("proclaim_no"), item.get("change_type"))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(item)
    return uniq


def resolve_law(api: LawApi, name: str, gubun: str = "법령") -> dict:
    """법령명을 정식 명칭·ID·MST로 확정한다(약칭·구 명칭 해석 포함)."""
    hint = resolve_alias_or_rename(name)
    queries = []
    if hint:
        queries.append(hint["target"])
    queries.append(name)

    primary = {"법령": "law", "행정규칙": "admrul", "자치법규": "ordin"}.get(gubun, "law")
    order = [primary] + [t for t in ALL_TARGETS if t != primary]
    attempts: list[dict] = []
    matched = None
    matched_target = ""
    fatal_error = ""

    for query in queries:
        for target in order:
            try:
                res = api.search_name(query, target=target)
            except ApiError as e:
                attempts.append({"query": query, "target": target, "error": e.short})
                if e.kind in ("auth", "config"):
                    fatal_error = e.user_message
                    break
                continue
            attempts.append({"query": query, "target": target, "count": len(res.items),
                             "total": res.total_count, "error": res.error})
            hit = _exact_match(res.items, query)
            if hit is None and query != name:
                hit = _exact_match(res.items, name)
            if hit:
                matched, matched_target = hit, target
                break
        if matched or fatal_error:
            break

    base = {
        "hint": hint,
        "matched_target": matched_target,
        "attempts": attempts,
        "deleted": [],
        "error": "",
        "suggestions": [],
        "api_error": fatal_error,
        "name_matches": False,
    }
    if fatal_error:
        return base

    if matched:
        want = (hint["target"] if hint else name)
        official = matched.get("name", "")
        base.update({
            "official_name": official,
            "law_id": matched.get("law_id", "") or "",
            "mst": matched.get("mst", "") or "",
            "change_type": matched.get("change_type", ""),
            "proclaim_date": matched.get("proclaim_date", ""),
            "enforce_date": matched.get("enforce_date", ""),
            "dept": matched.get("dept", ""),
            "url": matched.get("url", ""),
            "law_type": matched.get("law_type", ""),
        })
        base["name_matches"] = normalize_name(official) == normalize_name(want)
        abbr = matched.get("abbr") or ""
        base["matched_by_abbr"] = bool(abbr) and normalize_name(abbr) == normalize_name(want) \
            and not base["name_matches"]
        if matched_target != primary:
            base["corrected_from"] = TARGET_LABELS.get(primary, primary)
            base["corrected_to"] = TARGET_LABELS.get(matched_target, matched_target)
        return base

    # 검색 결과가 없을 때: 삭제(폐지) 데이터 목록 확인
    try:
        deleted = api.list_deleted(name)
        base["deleted"] = deleted.get("items") or []
    except ApiError as e:
        base["api_error"] = e.short

    # 유사 후보 안내
    try:
        res = api.search_name(name, target=primary, display=30)
        base["suggestions"] = _suggestions(name, res.items)
        base["error"] = res.error or ""
    except ApiError as e:
        base["error"] = e.user_message
    return base


def check_name(api: LawApi, name: str, gubun: str = "법령", check_upcoming: bool = False) -> NameCheck:
    """법령·지침명 한 건을 검사한다."""
    name = (name or "").strip()
    result = NameCheck(input_name=name, gubun=gubun or "법령")
    if not name:
        result.error = "빈 명칭"
        result.label = "⚠️ 확인 필요"
        result.note = "검사할 명칭이 비어 있습니다."
        return result

    resolved = resolve_law(api, name, result.gubun)
    result.hint = resolved.get("hint")
    result.matched_target = resolved.get("matched_target", "")
    result.corrected_from = resolved.get("corrected_from", "")
    result.corrected_to = resolved.get("corrected_to", "")
    result.suggestions = resolved.get("suggestions", [])
    result.error = resolved.get("api_error", "") or ""
    result.law_id = resolved.get("law_id", "") or ""
    result.mst = resolved.get("mst", "") or ""
    result.official_name = resolved.get("official_name", "") or ""
    result.change_type = resolved.get("change_type", "") or ""
    result.proclaim_date = resolved.get("proclaim_date", "") or ""
    result.enforce_date = resolved.get("enforce_date", "") or ""
    result.dept = resolved.get("dept", "") or ""
    result.url = resolved.get("url", "") or ""
    result.law_type = resolved.get("law_type", "") or ""
    result.matched_by_abbr = resolved.get("matched_by_abbr", False)

    if result.official_name:
        result.matched_target = result.matched_target or TARGET_LABELS.get("law", "법령")
        if check_upcoming:
            result.upcoming = _upcoming_items(api, result.official_name, result.law_id or None)
        _classify_found(result, name)
        return result

    # 찾지 못한 경우
    ab = abolition_hint(name)
    if ab:
        result.status, result.label = "abolished", "⛔ 폐지·통합된 구법령"
        result.note = ab["note"] + " 현행 대체 법령을 공식 원문에서 확인하세요."
    elif resolved.get("deleted"):
        result.status, result.label = "abolished", "⛔ 삭제(폐지) 데이터 확인"
        names = ", ".join(i.get("name", "") for i in resolved["deleted"][:3] if i.get("name"))
        result.note = (
            "국가법령정보센터 '삭제 데이터' 목록에서 같은 이름이 확인되었습니다. "
            + (f"({names}) " if names else "")
            + "폐지된 법령일 수 있으니 현행 법령을 확인하세요."
        )
    elif result.error:
        result.status, result.label = "error", "⚠️ 확인 필요(오류)"
        result.note = result.error
    else:
        if result.suggestions:
            result.status, result.label = "mismatch", "❗ 명칭 불일치"
            result.note = (
                "입력한 명칭과 정확히 같은 법령을 찾지 못했습니다. "
                f"유사 후보: {' / '.join(result.suggestions[:3])}. "
                "명칭을 그대로 인용할지, 후보 중 하나로 고칠지 확인하세요."
            )
        else:
            result.status, result.label = "notfound", "⚠️ 검색결과 없음"
            result.note = (
                "현재 검색 결과가 없습니다. 폐지로 단정하지 말고 명칭·구분·연혁을 공식 사이트에서 확인하세요."
            )
        if result.hint:
            result.note = f"{result.hint['note']} (조회 명칭: {result.hint['target']}) " + result.note
    return result


def _classify_found(result: NameCheck, name: str) -> None:
    target_name = result.hint["target"] if result.hint else name
    name_matches = normalize_name(result.official_name) == normalize_name(target_name)
    tail = ""
    earliest = result.upcoming_earliest
    if earliest:
        tail = f" 시행 예정 개정({format_date(earliest)} 시행)이 있으니 제안서 반영 여부를 확인하세요."

    if "폐지" in (result.change_type or ""):
        result.status, result.label = "abolished", "⛔ 폐지 표시"
        result.note = "검색 결과의 제개정 구분이 '폐지'입니다. 대체 법령을 공식 원문에서 확인하세요." + tail
        return
    if result.hint and result.hint["kind"] == "rename" and name_matches:
        result.status, result.label = "renamed", "🟠 제명 변경(구 명칭)"
        result.note = (
            f"현재 정식명칭: {result.official_name}. {result.hint['note']} "
            f"제안요청서 표기 수정을 검토하세요.{tail}"
        )
        return
    if result.hint and result.hint["kind"] == "alias" and name_matches:
        result.status, result.label = "alias", "🟣 약칭 사용"
        result.note = f"정식명칭: {result.official_name}. 제안요청서에는 정식명칭 표기를 권장합니다.{tail}"
        return
    if result.matched_by_abbr:
        result.status, result.label = "alias", "🟣 약칭 사용"
        result.note = (
            f"정식명칭: {result.official_name}. 입력하신 명칭은 약칭으로 확인됩니다. "
            f"정식명칭 표기를 권장합니다.{tail}"
        )
        return
    if name_matches and result.corrected_from:
        result.status, result.label = "corrected", "🔵 명칭 일치(구분 보정)"
        result.note = f"{result.corrected_to}(으)로 분류되어 확인되었습니다.{tail}"
        return
    if name_matches:
        result.status, result.label = "ok", "✅ 명칭 일치"
        result.note = f"검색된 정식 명칭과 일치합니다. 시행일·연혁은 원문에서 최종 확인하세요.{tail}"
        return

    extra = f" {result.hint['note']}" if result.hint else ""
    result.status, result.label = "mismatch", "❗ 명칭 불일치"
    result.note = (
        f"정식 명칭은 '{result.official_name}'입니다(입력: '{name}'). "
        f"개정·명칭 변경·입력 오류 가능성이 있습니다.{extra}{tail}"
    )


def attach_mentions(results: list[NameCheck], text: str) -> None:
    """문서 본문이 있으면 언급 횟수와 문맥을 채운다."""
    if not text:
        return
    from .extract import mention_info
    for r in results:
        count, snippet = mention_info(text, r.input_name)
        r.mentions, r.context = count, snippet


def verify_names(api: LawApi, items: list[tuple[str, str | None]], *, text: str = "",
                 check_upcoming: bool = False, progress=None, max_workers: int = 1) -> list[NameCheck]:
    """
    (명칭, 구분) 목록을 검사한다.
    progress(done, total, message) 콜백은 메인 스레드에서 호출된다.
    """
    items = [(n, g or "법령") for n, g in items if (n or "").strip()]
    total = len(items)
    results: list[NameCheck] = [None] * total  # type: ignore[list-item]

    def work(idx: int, name: str, gubun: str) -> tuple[int, NameCheck]:
        try:
            return idx, check_name(api, name, gubun, check_upcoming=check_upcoming)
        except Exception as exc:  # 예상치 못한 오류가 배치 전체를 멈추지 않게 한다
            res = NameCheck(input_name=name, gubun=gubun)
            res.status, res.label = "error", "⚠️ 확인 필요(오류)"
            res.note = f"검사 중 오류: {exc}"
            res.error = str(exc)
            return idx, res

    if max_workers and max_workers > 1 and total > 2:
        with ThreadPoolExecutor(max_workers=min(max_workers, 6)) as pool:
            futures = {
                pool.submit(work, i, name, gubun): (i, name)
                for i, (name, gubun) in enumerate(items)
            }
            done = 0
            for fut in as_completed(futures):
                i, name = futures[fut]
                try:
                    idx, res = fut.result()
                except Exception as e:  # pragma: no cover - 방어용
                    res = NameCheck(input_name=name, gubun=items[i][1])
                    res.status, res.label, res.error = "error", "⚠️ 확인 필요(오류)", str(e)
                    idx = i
                results[idx] = res
                done += 1
                if progress:
                    progress(done, total, f"검사 중 ({done}/{total}): {res.input_name}")
    else:
        for i, (name, gubun) in enumerate(items):
            _, res = work(i, name, gubun)
            results[i] = res
            if progress:
                progress(i + 1, total, f"검사 중 ({i + 1}/{total}): {name}")

    results = [r for r in results if r is not None]
    attach_mentions(results, text)
    return results


# ------------------------------------------------------------------
# 조문 검증
# ------------------------------------------------------------------
def classify_article(article: dict, parsed: dict | None = None) -> tuple[str, str, str, str]:
    """(status, label, note, 항·호 확인문)"""
    if not article:
        return "nohit", "⚠️ 확인 필요", "조문을 확인하지 못했습니다. 법령명과 조문 번호를 확인해 주세요.", ""
    if article.get("deleted"):
        return "deleted", "⛔ 삭제된 조문", "해당 조문은 삭제된 것으로 보입니다. 인용 조문을 공식 원문에서 다시 확인하세요.", ""
    content = (article.get("content") or "").strip()
    if not content and not article.get("hang"):
        return "nohit", "⚠️ 본문 없음", "API 응답에 조문 본문이 없습니다. 공식 원문을 확인하세요.", ""

    verified = ""
    hang_nodes = article.get("hang") or []
    if parsed and (parsed.get("hang") or parsed.get("ho") not in (None, "", "각호")):
        if not hang_nodes:
            # API가 항 구조를 주지 않은 경우엔 '불일치'로 단정하지 않는다
            verified = "항·호 구조 정보 없음(원문 확인)"
        elif parsed.get("hang"):
            h = next((h for h in hang_nodes if str(h.get("no")) == str(parsed["hang"])), None)
            if h is None:
                return ("mismatch", "⚠️ 항 불일치",
                        f"제{parsed['hang']}항을 조문 구조에서 확인하지 못했습니다. 인용 항 번호를 확인하세요.", "")
            verified = f"제{parsed['hang']}항 확인"
            if parsed.get("ho") not in (None, "", "각호"):
                ho = next((x for x in h.get("ho") or [] if str(x.get("no")) == str(parsed["ho"])), None)
                if ho is None:
                    return ("mismatch", "⚠️ 호 불일치",
                            f"제{parsed['hang']}항에 제{parsed['ho']}호가 없습니다. 인용 호 번호를 확인하세요.", verified)
                verified += f"·제{parsed['ho']}호 확인"
        else:
            found = any(str(ho.get("no")) == str(parsed["ho"])
                        for h in hang_nodes for ho in h.get("ho") or [])
            if not found:
                return ("mismatch", "⚠️ 호 불일치",
                        f"제{parsed['ho']}호를 조문 구조에서 확인하지 못했습니다.", "")
            verified = f"제{parsed['ho']}호 확인"

    if str(article.get("changed") or "").strip().upper() in {"Y", "예"}:
        return ("changed", "🟠 변경 표시",
                "조문 변경 표시가 있습니다. 최근 개정 내용을 확인해 인용이 여전히 유효한지 검토하세요.", verified)
    return ("ok", "✅ 조문 확인", "현행 조문이 조회되었습니다. 인용 취지와 내용이 맞는지는 직접 확인하세요.", verified)


def _matched_segment(article: dict, parsed: dict | None) -> str:
    """인용한 항·호에 해당하는 조문 조각을 찾아 준다(화면 하이라이트용)."""
    if not parsed or not article:
        return ""
    hang_nodes = article.get("hang") or []
    if not hang_nodes:
        return ""
    hang_no = parsed.get("hang")
    ho_no = parsed.get("ho")
    if hang_no:
        h = next((h for h in hang_nodes if str(h.get("no")) == str(hang_no)), None)
        if not h:
            return ""
        if ho_no not in (None, "", "각호"):
            ho = next((x for x in h.get("ho") or [] if str(x.get("no")) == str(ho_no)), None)
            if ho:
                return f"제{hang_no}항 제{ho_no}호: {ho.get('text', '')}".strip()
        return f"제{hang_no}항: {h.get('text', '')}".strip()
    if ho_no not in (None, "", "각호"):
        for h in hang_nodes:
            for ho in h.get("ho") or []:
                if str(ho.get("no")) == str(ho_no):
                    return f"제{h.get('no')}항 제{ho_no}호: {ho.get('text', '')}".strip()
    return ""


def check_article(api: LawApi, law_name: str, article_text: str, context: str = "") -> ArticleCheck:
    """법령명 + 조문(항·호 포함) 한 건을 검증한다."""
    result = ArticleCheck(law_input=(law_name or "").strip(), article_input=(article_text or "").strip(),
                          context=context or "")
    if not result.law_input or not result.article_input:
        result.error = "법령명과 조문을 모두 입력해 주세요."
        result.label, result.note = "⚠️ 확인 필요", result.error
        return result

    parsed = parse_article_label(result.article_input)
    if not parsed:
        result.error = "조문은 '제2조' 또는 '제10조의2' 형식으로 입력해 주세요."
        result.label, result.note = "⚠️ 확인 필요", result.error
        return result

    resolved = resolve_law(api, result.law_input, "법령")
    result.official_name = resolved.get("official_name", "") or ""
    result.law_id = resolved.get("law_id", "") or ""
    result.mst = resolved.get("mst", "") or ""
    result.url = resolved.get("url", "") or ""

    if not result.official_name:
        result.status, result.label = "nohit", "⚠️ 법령 확인 필요"
        result.note = "법령명을 정식 명칭으로 확인하지 못했습니다. 법령명을 정확히 입력해 주세요."
        if resolved.get("suggestions"):
            result.note += f" 유사 후보: {' / '.join(resolved['suggestions'][:3])}"
        result.error = resolved.get("api_error", "") or resolved.get("error", "")
        return result

    if resolved.get("matched_target") and resolved["matched_target"] != "law":
        result.status, result.label = "nohit", "⚠️ 조문 조회 미지원"
        result.note = "행정규칙·자치법규는 조문 단위 자동 조회를 지원하지 않습니다. 공식 원문에서 직접 확인해 주세요."
        return result

    if normalize_name(result.official_name) != normalize_name(
            resolved["hint"]["target"] if resolved.get("hint") else result.law_input) \
            and not resolved.get("matched_by_abbr"):
        result.status, result.label = "nohit", "❗ 법령명 불일치"
        result.note = f"입력한 법령명과 검색된 정식 명칭이 다릅니다: {result.official_name}"
        if resolved.get("suggestions"):
            result.note += f" (유사 후보: {' / '.join(resolved['suggestions'][:3])})"
        return result

    try:
        lookup = api.get_article(result.law_id or None, result.article_input, mst=result.mst or None)
    except ApiError as e:
        result.status, result.label = "error", "⚠️ 조회 오류"
        result.note = e.user_message
        result.error = e.short
        return result

    article = lookup.get("article")
    basic = lookup.get("basic") or {}
    if bucket := basic.get("법령명_한글"):
        result.official_name = bucket
    if not article:
        result.status, result.label = "nohit", "⚠️ 조문 확인 필요"
        result.note = lookup.get("error") or "해당 조문을 확인하지 못했습니다. 조문 번호를 확인해 주세요."
        return result

    result.article_no = article.get("no", "") or format_article_label(parsed["main"], parsed["sub"])
    result.title = article.get("title", "")
    result.effective_date = article.get("effective_date", "")
    result.changed = article.get("changed", "")
    result.text = article.get("text", "")
    status, label, note, verified = classify_article(article, parsed)
    result.status, result.label, result.note, result.hang_verified = status, label, note, verified
    result.matched_text = _matched_segment(article, parsed)
    return result


def verify_articles(api: LawApi, pairs: list[dict], *, progress=None, max_workers: int = 1) -> list[ArticleCheck]:
    """[{law, article, context}] 목록을 검증한다."""
    pairs = [p for p in pairs if (p.get("law") or "").strip() and (p.get("article") or "").strip()]
    total = len(pairs)
    results: list[ArticleCheck] = [None] * total  # type: ignore[list-item]

    def work(i: int, p: dict) -> tuple[int, ArticleCheck]:
        try:
            return i, check_article(api, p.get("law", ""), p.get("article", ""), p.get("context", ""))
        except Exception as exc:
            res = ArticleCheck(law_input=p.get("law", ""), article_input=p.get("article", ""))
            res.status, res.label = "error", "⚠️ 조회 오류"
            res.note = f"조회 중 오류: {exc}"
            res.error = str(exc)
            return i, res

    if max_workers and max_workers > 1 and total > 2:
        with ThreadPoolExecutor(max_workers=min(max_workers, 6)) as pool:
            futures = {pool.submit(work, i, p): i for i, p in enumerate(pairs)}
            done = 0
            for fut in as_completed(futures):
                i = futures[fut]
                try:
                    idx, res = fut.result()
                except Exception as e:  # pragma: no cover
                    res = ArticleCheck(law_input=pairs[i].get("law", ""), article_input=pairs[i].get("article", ""))
                    res.status, res.label, res.error = "error", "⚠️ 조회 오류", str(e)
                    idx = i
                results[idx] = res
                done += 1
                if progress:
                    progress(done, total, f"조문 조회 중 ({done}/{total})")
    else:
        for i, p in enumerate(pairs):
            _, res = work(i, p)
            results[i] = res
            if progress:
                progress(i + 1, total, f"조문 조회 중 ({i + 1}/{total}): {p.get('law','')} {p.get('article','')}")

    return [r for r in results if r is not None]


# ------------------------------------------------------------------
# 법령 체계(3단) · 위임 조문
# ------------------------------------------------------------------
def law_system(api: LawApi, law_name: str, *, include_delegation: bool = True) -> dict:
    """
    법률 → 시행령 → 시행규칙의 존재·시행일·위임조문을 확인한다.
    - 이름 파생 검색(항상) + 3단비교 API(knd=2, 가능할 때)
    """
    out = {"input": law_name, "nodes": [], "delegation": [], "delegated_laws": [],
           "error": "", "notes": [], "base": None}

    resolved = resolve_law(api, law_name, "법령")
    if not resolved.get("official_name"):
        out["error"] = resolved.get("api_error") or "법령명을 확인하지 못했습니다."
        return out

    base_name = clean_law_name(resolved["official_name"])
    base_role = "시행령" if base_name.endswith("시행령") else (
        "시행규칙" if base_name.endswith("시행규칙") else "법률")
    out["base"] = {
        "role": base_role,
        "name": resolved["official_name"],
        "enforce_date": resolved.get("enforce_date", ""),
        "change_type": resolved.get("change_type", ""),
        "dept": resolved.get("dept", ""),
        "url": resolved.get("url", ""),
        "status": "확인",
        "mst": resolved.get("mst", ""),
        "law_id": resolved.get("law_id", ""),
    }
    out["nodes"].append(out["base"])

    for kind, sub_name in sub_law_names(base_name).items():
        node = {"role": kind, "name": sub_name, "enforce_date": "", "change_type": "",
                "dept": "", "url": "", "status": "없음", "mst": "", "law_id": ""}
        try:
            res = api.search_name(sub_name, target="law", display=20)
            hit = _exact_match(res.items, sub_name)
            if hit:
                node.update({
                    "name": hit.get("name", sub_name),
                    "enforce_date": hit.get("enforce_date", ""),
                    "change_type": hit.get("change_type", ""),
                    "dept": hit.get("dept", ""),
                    "url": hit.get("url", ""),
                    "status": "확인",
                    "mst": hit.get("mst", ""),
                    "law_id": hit.get("law_id", ""),
                })
            else:
                node["status"] = "검색 안 됨"
                if res.items:
                    node["near"] = " / ".join(i.get("name", "") for i in res.items[:3])
        except ApiError as e:
            node["status"] = "오류"
            node["error"] = e.short
        out["nodes"].append(node)

    if include_delegation and resolved.get("mst"):
        try:
            tier = api.get_three_tier(resolved["mst"], knd=2)
            if tier.get("error"):
                out["notes"].append(f"3단비교 API: {tier['error']}")
            else:
                out["delegation"] = tier.get("rows") or []
        except ApiError as e:
            out["notes"].append(f"3단비교 API 오류: {e.short}")
        try:
            dl = api.get_delegated(mst=resolved["mst"])
            out["delegated_laws"] = dl.get("items") or []
        except ApiError as e:
            out["notes"].append(f"위임법령 API 오류: {e.short}")

    # 위임 표현이 있는 조문 힌트(3단비교가 비었을 때 보조)
    if include_delegation and not out["delegation"] and resolved.get("mst"):
        try:
            body = api.get_law(mst=resolved["mst"])
            hints = []
            for art in body.get("articles") or []:
                kinds = delegation_signals(art.get("text", ""))
                if kinds:
                    hints.append({"article": art.get("no", ""), "title": art.get("title", ""),
                                  "kinds": kinds, "text": truncate(art.get("text", ""), 200)})
            out["delegation_hint"] = hints[:60]
        except ApiError as e:
            out["notes"].append(f"본문 조회 오류: {e.short}")
    return out


# ------------------------------------------------------------------
# 시행 예정 · 연혁 · 신구 비교
# ------------------------------------------------------------------
def upcoming_changes(api: LawApi, law_name: str) -> dict:
    resolved = resolve_law(api, law_name, "법령")
    out = {"input": law_name, "official_name": resolved.get("official_name", ""),
           "items": [], "error": resolved.get("api_error", "")}
    if not out["official_name"]:
        out["error"] = out["error"] or "법령명을 확인하지 못했습니다."
        return out
    out["items"] = _upcoming_items(api, out["official_name"], resolved.get("law_id") or None)
    return out


def _articles_map(articles: list[dict]) -> dict:
    return {a.get("no", ""): a for a in articles or [] if a.get("no")}


def _norm_for_diff(text: str) -> str:
    return " ".join((text or "").split())


def diff_versions(api: LawApi, law_name: str, max_items: int = 200) -> dict:
    """
    현행본과 직전 시행본을 조문 단위로 비교한다(자체 구현 신구 대조).
    """
    out = {"input": law_name, "current": None, "previous": None, "changes": [],
           "counts": {}, "error": "", "note": ""}
    resolved = resolve_law(api, law_name, "법령")
    if not resolved.get("official_name") or not resolved.get("mst"):
        out["error"] = resolved.get("api_error") or "법령 정보를 확인하지 못했습니다."
        return out

    official = resolved["official_name"]
    current_mst = resolved["mst"]
    today = today_kst()
    try:
        hist = api.search_history(official, lid=resolved.get("law_id") or None)
    except ApiError as e:
        out["error"] = e.user_message
        return out

    candidates = []
    for item in hist.items:
        if normalize_name(item.get("name")) != normalize_name(official):
            continue
        d = item.get("enforce_ymd")
        if not d or d >= today:
            continue
        if str(item.get("mst")) == str(current_mst):
            continue
        candidates.append((d, item))
    if not candidates:
        out["error"] = "비교할 이전 시행본을 찾지 못했습니다(연혁 목록에 과거 시행본이 없음)."
        return out

    _prev_date, prev_item = max(candidates, key=lambda x: x[0])
    try:
        cur_body = api.get_law(mst=current_mst)
        prev_body = api.get_law(mst=prev_item.get("mst"))
    except ApiError as e:
        out["error"] = e.user_message
        return out

    cur_articles = _articles_map(cur_body.get("articles") or [])
    prev_articles = _articles_map(prev_body.get("articles") or [])
    out["current"] = {"mst": current_mst, "enforce_date": cur_body.get("basic", {}).get("시행일자",
                     resolved.get("enforce_date", "")),
                     "article_count": len(cur_articles)}
    out["previous"] = {"mst": prev_item.get("mst"), "enforce_date": prev_item.get("enforce_date", ""),
                       "article_count": len(prev_articles)}

    all_nos = sorted(set(cur_articles) | set(prev_articles),
                     key=lambda s: (int("".join(ch for ch in s.split("조")[0] if ch.isdigit()) or 0), s))
    added = removed = changed = 0
    for no in all_nos:
        cur = cur_articles.get(no)
        prev = prev_articles.get(no)
        cur_text, prev_text = _norm_for_diff(cur.get("text") if cur else ""), _norm_for_diff(prev.get("text") if prev else "")
        if cur and not prev:
            added += 1
            out["changes"].append({"조문": no, "구분": "신설", "현행": truncate(cur_text, 300), "이전": ""})
        elif prev and not cur:
            removed += 1
            out["changes"].append({"조문": no, "구분": "삭제", "현행": "", "이전": truncate(prev_text, 300)})
        elif cur_text != prev_text:
            changed += 1
            out["changes"].append({"조문": no, "구분": "변경", "현행": truncate(cur_text, 300),
                                   "이전": truncate(prev_text, 300)})
    out["counts"] = {"신설": added, "삭제": removed, "변경": changed, "비교조문": len(all_nos)}
    if len(out["changes"]) > max_items:
        out["note"] = f"변경 {len(out['changes'])}건 중 {max_items}건만 표시합니다."
        out["changes"] = out["changes"][:max_items]
    if not added and not removed and not changed:
        out["note"] = "직전 시행본과 조문 본문이 동일합니다(조문 단위 비교)."
    return out


def old_new_table(api: LawApi, law_name: str) -> dict:
    """법제처 신구법 대조 API 원문(구조 해석 실패 시 원문 텍스트 포함)."""
    resolved = resolve_law(api, law_name, "법령")
    if not resolved.get("official_name") or not resolved.get("mst"):
        return {"error": "법령 정보를 확인하지 못했습니다.", "pairs": []}
    try:
        res = api.get_old_new(resolved["mst"])
    except ApiError as e:
        return {"error": e.user_message, "pairs": []}
    res["official_name"] = resolved["official_name"]
    return res


# ------------------------------------------------------------------
# 문서 단위 종합 검사
# ------------------------------------------------------------------
def analyze_document(api: LawApi, text: str, *, check_upcoming: bool = False,
                     verify_citation_articles: bool = True, max_articles: int = 40,
                     progress=None, max_workers: int = 1) -> dict:
    """
    문서 본문 전체를 한 번에 점검한다.
    반환: {names, articles, annexes, stats, extracted_laws, citations}
    """
    from .extract import extract_annex_refs, extract_citations, extract_law_names

    law_names = extract_law_names(text)
    citations = extract_citations(text)
    annexes = extract_annex_refs(text)

    names: list[NameCheck] = []
    if law_names:
        names = verify_names(api, [(n, None) for n in law_names], text=text,
                             check_upcoming=check_upcoming, progress=progress,
                             max_workers=max_workers)

    articles: list[ArticleCheck] = []
    if verify_citation_articles and citations:
        subset = citations[:max_articles]
        articles = verify_articles(api, subset, progress=None, max_workers=max_workers)

    stats = {
        "법령명": len(law_names),
        "인용 조문": len(citations),
        "검증 조문": len(articles),
        "별표 인용": len(annexes),
        "문제 명칭": sum(1 for n in names if n.needs_action),
        "문제 조문": sum(1 for a in articles if a.is_problem),
    }
    return {
        "extracted_laws": law_names,
        "citations": citations,
        "annexes": annexes,
        "names": names,
        "articles": articles,
        "stats": stats,
    }
