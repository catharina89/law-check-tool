# -*- coding: utf-8 -*-
"""
lawcheck.api — 국가법령정보센터 Open API 래퍼
===========================================
target별 호출 방법을 한 곳에 모으고, 응답을 파싱해 dict로 돌려준다.
호출 실패는 ApiError로 올리며, 호출부(verify)에서 결과표에 담는다.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from . import xmlparse as X
from .config import DEFAULT_SEARCH_DISPLAY, MAX_SEARCH_DISPLAY, SEARCH_URL, SERVICE_URL
from .extract import article_to_jo_code, parse_article_label
from .httpclient import ApiError, HttpClient, Response


@dataclass
class SearchResult:
    query: str
    target: str
    total_count: int
    items: list
    error: str | None = None
    raw_text: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.items)

    @property
    def names(self) -> list[str]:
        return [i.get("name", "") for i in self.items if i.get("name")]


class LawApi:
    """법제처 DRF API 클라이언트."""

    def __init__(self, oc: str, http: HttpClient | None = None):
        self.oc = (oc or "").strip()
        self.http = http or HttpClient()

    # -- 내부 ------------------------------------------------------
    def _require_oc(self) -> None:
        if not self.oc:
            raise ApiError("config", "API 인증값(OC)이 설정되지 않았습니다.")

    def _search_raw(self, params: dict, allow_html: bool = False) -> Response:
        self._require_oc()
        return self.http.get(SEARCH_URL, params, allow_html=allow_html)

    def _service_raw(self, params: dict) -> Response:
        self._require_oc()
        return self.http.get(SERVICE_URL, params)

    # -- 검색 ------------------------------------------------------
    def search(self, target: str = "law", query: str = "", *, display: int = DEFAULT_SEARCH_DISPLAY,
               page: int = 1, search_range: int | None = None, nw: str | None = None,
               sort: str | None = None, ef_yd: str | None = None, lid: str | None = None,
               knd: str | None = None, use_cache: bool = True) -> SearchResult:
        """lawSearch.do 공통 검색."""
        params = {
            "OC": self.oc, "target": target, "type": "XML",
            "query": query or None,
            "display": str(min(max(int(display or DEFAULT_SEARCH_DISPLAY), 1), MAX_SEARCH_DISPLAY)),
            "page": str(page or 1) if (page or 1) > 1 else None,
            "search": str(search_range) if search_range else None,
            "nw": nw, "sort": sort, "efYd": ef_yd, "LID": lid, "knd": knd,
        }
        self._require_oc()
        resp = self.http.get(SEARCH_URL, params, use_cache=use_cache)
        parsed = X.parse_search(resp.text, target)
        return SearchResult(
            query=query or "", target=target,
            total_count=parsed.get("total_count") or 0,
            items=parsed.get("items") or [],
            error=parsed.get("error"),
            raw_text=parsed.get("raw_text", ""),
        )

    def search_name(self, name: str, target: str = "law", display: int = DEFAULT_SEARCH_DISPLAY,
                    search_range: int | None = None, nw: str | None = None) -> SearchResult:
        return self.search(target=target, query=name, display=display,
                           search_range=search_range, nw=nw)

    def search_upcoming(self, name: str, lid: str | None = None) -> SearchResult:
        """시행 예정 개정 목록(eflaw + nw=2)."""
        return self.search(target="eflaw", query=name, display=MAX_SEARCH_DISPLAY, nw="2", lid=lid)

    def search_history(self, name: str, lid: str | None = None) -> SearchResult:
        """연혁(폐지·구버전 포함) 목록(eflaw + nw=1)."""
        return self.search(target="eflaw", query=name, display=MAX_SEARCH_DISPLAY, nw="1", lid=lid)

    def search_body_keyword(self, keyword: str, target: str = "law",
                            display: int = DEFAULT_SEARCH_DISPLAY) -> SearchResult:
        """조문 본문 검색(search=2) — 특정 문구가 들어 있는 법령 찾기."""
        return self.search(target=target, query=keyword, display=display, search_range=2)

    # -- 본문 ------------------------------------------------------
    def get_law(self, *, mst: str | None = None, law_id: str | None = None,
                jo: str | None = None, ef_yd: str | None = None,
                target: str | None = None) -> dict:
        """법령 본문(전체 또는 특정 조문)."""
        if not mst and not law_id:
            raise ApiError("config", "법령일련번호(MST) 또는 법령ID가 필요합니다.")
        use_target = target or ("eflaw" if (ef_yd and mst) else "law")
        params = {"OC": self.oc, "target": use_target, "type": "XML",
                  "MST": mst, "ID": law_id if not mst else None,
                  "JO": jo, "efYd": ef_yd if use_target == "eflaw" else None}
        resp = self._service_raw(params)
        body = X.parse_law_body(resp.text)
        body["target"] = use_target
        body["url"] = resp.url
        body["from_cache"] = resp.from_cache
        return body

    def get_article(self, law_id: str | None, article: str, *, mst: str | None = None) -> dict:
        """조문 단건(lawjosub) — 항·호·목 구조 포함."""
        parsed = parse_article_label(article)
        if not parsed:
            raise ApiError("config", "'제2조' 또는 '제10조의2' 형식으로 조문을 입력해 주세요.")
        jo = article_to_jo_code(parsed)
        params = {"OC": self.oc, "target": "lawjosub", "type": "XML",
                  "ID": law_id, "MST": None if law_id else mst, "JO": jo}
        resp = self._service_raw(params)
        result = X.parse_article_lookup(resp.text)
        result["jo"] = jo
        result["url"] = resp.url
        # 응답에 여러 조문이 오면 요청한 조문을 골라낸다(첫 조문을 그대로 쓰지 않는다)
        articles = result.get("articles") or []
        if len(articles) > 1:
            match = next((a for a in articles
                          if a.get("main") == parsed["main"]
                          and (a.get("sub") or 0) == (parsed.get("sub") or 0)), None)
            if match:
                result["article"] = match
        if result.get("error") and not result.get("article"):
            # lawjosub 미지원·스키마 차이 대비: 본문 조회 후 조문 추출
            try:
                body = self.get_law(mst=mst, law_id=law_id, jo=jo)
                art = X.find_article(body.get("articles") or [], parsed["main"], parsed["sub"] or 0)
                if art:
                    return {"article": art, "articles": [art], "basic": body.get("basic", {}),
                            "error": None, "raw_text": "", "jo": jo, "url": body.get("url", ""),
                            "fallback": True}
            except ApiError:
                pass
        return result

    def get_three_tier(self, mst: str, knd: int = 2) -> dict:
        """3단비교(knd=1 인용조문, knd=2 위임조문)."""
        params = {"OC": self.oc, "target": "thdCmp", "type": "XML", "MST": mst, "knd": str(knd)}
        resp = self._service_raw(params)
        out = X.parse_three_tier(resp.text)
        out["url"] = resp.url
        return out

    def get_old_new(self, mst: str, law_id: str | None = None) -> dict:
        """신구법 대조 본문."""
        params = {"OC": self.oc, "target": "oldAndNew", "type": "XML",
                  "MST": mst, "ID": None if mst else law_id}
        resp = self._service_raw(params)
        out = X.parse_old_new(resp.text)
        out["url"] = resp.url
        return out

    def get_delegated(self, mst: str | None = None, law_id: str | None = None) -> dict:
        """위임법령 조회(lsDelegated) — 이 법령이 위임한 하위법령 목록."""
        params = {"OC": self.oc, "target": "lsDelegated", "type": "XML",
                  "MST": mst, "ID": law_id if not mst else None}
        resp = self._service_raw(params)
        return X.parse_generic_list(resp.text, "lsDelegated")

    # -- 목록형 부가서비스 ----------------------------------------
    def list_appendix(self, law_name: str, knd: int | None = None) -> dict:
        """별표·서식 목록(licbyl)."""
        params = {"OC": self.oc, "target": "licbyl", "type": "XML", "query": law_name,
                  "search": "2", "display": "100", "knd": str(knd) if knd else None}
        resp = self._search_raw(params)
        return X.parse_generic_list(resp.text, "licbyl")

    def list_abbreviations(self, query: str = "") -> dict:
        """법률명 약칭 목록(lsAbrv)."""
        params = {"OC": self.oc, "target": "lsAbrv", "type": "XML",
                  "query": query or None, "display": "100"}
        resp = self._search_raw(params)
        return X.parse_generic_list(resp.text, "lsAbrv")

    def list_deleted(self, query: str) -> dict:
        """삭제(폐지) 데이터 목록(datDel)."""
        params = {"OC": self.oc, "target": "datDel", "type": "XML", "query": query, "display": "100"}
        resp = self._search_raw(params)
        return X.parse_generic_list(resp.text, "datDel")

    def list_article_history(self, law_id: str | None, jo: str | None = None,
                            from_reg: str | None = None, to_reg: str | None = None) -> dict:
        """일자별·조문별 개정 이력(lsJoHstInf)."""
        params = {"OC": self.oc, "target": "lsJoHstInf", "type": "XML", "ID": law_id,
                  "JO": jo, "fromRegDt": from_reg, "toRegDt": to_reg, "display": "100"}
        resp = self._search_raw(params)
        return X.parse_generic_list(resp.text, "lsJoHstInf")

    def list_law_history(self, reg_dt: str) -> dict:
        """법령 변경이력(lsHstInf) — 특정 공포일의 변경 목록."""
        params = {"OC": self.oc, "target": "lsHstInf", "type": "XML", "regDt": reg_dt, "display": "100"}
        resp = self._search_raw(params)
        return X.parse_generic_list(resp.text, "lsHstInf")

    def list_linked_ordinances(self, law_id: str | None = None, mst: str | None = None) -> dict:
        """법령 기준 자치법규 연계(lnkLs)."""
        params = {"OC": self.oc, "target": "lnkLs", "type": "XML",
                  "ID": law_id, "MST": mst}
        resp = self._search_raw(params)
        return X.parse_generic_list(resp.text, "lnkLs")

    # -- 진단 ------------------------------------------------------
    def diagnose(self) -> dict:
        """인증값·연결 상태를 실제 호출로 확인한다."""
        if not self.oc:
            return {"ok": False, "kind": "config",
                    "message": "API 인증값(OC)이 설정되지 않았습니다. Secrets의 LAW_API_OC를 확인해 주세요."}
        started = time.time()
        try:
            res = self.search(target="law", query="민법", display=1, use_cache=False)
            elapsed = int((time.time() - started) * 1000)
            if res.items:
                return {"ok": True, "kind": "ok", "elapsed_ms": elapsed,
                        "message": f"정상 동작합니다. 예시 조회 「{res.items[0].get('name','')}」 ({elapsed}ms)",
                        "sample": res.items[0]}
            return {"ok": False, "kind": "notfound", "elapsed_ms": elapsed,
                    "message": res.error or "응답은 받았지만 결과가 비어 있습니다."}
        except ApiError as e:
            return {"ok": False, "kind": e.kind, "message": e.user_message}

    def open_law_url(self, law_id: str | None, mst: str | None = None) -> str:
        """국가법령정보센터 원문 링크(공식 상세 페이지)."""
        if law_id:
            return f"https://www.law.go.kr/법령/법령상세/{law_id}"
        if mst:
            return f"https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq={mst}"
        return "https://www.law.go.kr"
