# -*- coding: utf-8 -*-
"""테스트 공용 픽스처 — 실제 API 응답 스키마를 본뜬 XML 표본."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lawcheck.api import LawApi, SearchResult  # noqa: E402
from lawcheck.httpclient import Response, Stats  # noqa: E402


# ------------------------------------------------------------------
# XML 표본
# ------------------------------------------------------------------
LAW_SEARCH_XML = """<?xml version="1.0" encoding="UTF-8"?>
<LawSearch>
  <target>law</target>
  <키워드>개인정보 보호법</키워드>
  <section>1</section>
  <totalCnt>2</totalCnt>
  <page>1</page>
  <law id="1">
    <법령일련번호>283333</법령일련번호>
    <현행연혁코드>현행</현행연혁코드>
    <법령ID>011357</법령ID>
    <법령명한글>개인정보 보호법</법령명한글>
    <법령약칭명></법령약칭명>
    <공포일자>20240315</공포일자>
    <공포번호>제20355호</공포번호>
    <제개정구분명>일부개정</제개정구분명>
    <소관부처명>개인정보보호위원회</소관부처명>
    <법령구분명>법률</법령구분명>
    <시행일자>20240915</시행일자>
    <법령상세링크>https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=283333</법령상세링크>
  </law>
  <law id="2">
    <법령일련번호>270001</법령일련번호>
    <법령ID>011358</법령ID>
    <법령명한글>개인정보 보호법 시행령</법령명한글>
    <공포일자>20230501</공포일자>
    <제개정구분명>일부개정</제개정구분명>
    <소관부처명>개인정보보호위원회</소관부처명>
    <시행일자>20230701</시행일자>
  </law>
</LawSearch>
"""

EMPTY_SEARCH_XML = """<?xml version="1.0" encoding="UTF-8"?>
<LawSearch>
  <target>law</target>
  <totalCnt>0</totalCnt>
  <page>1</page>
</LawSearch>
"""

AUTH_FAIL_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <result>사용자 정보 검증에 실패하였습니다.</result>
  <msg>OPEN API 호출 시 사용자 검증을 위하여 정확한 서버장비의 IP주소 및 도메인주소를 등록해 주세요.</msg>
</Response>
"""

HTML_ERROR = """<!DOCTYPE html><html><head><title>오류</title></head><body>오류가 발생했습니다</body></html>"""

ADMRUL_SEARCH_XML = """<?xml version="1.0" encoding="UTF-8"?>
<AdmRulSearch>
  <totalCnt>1</totalCnt>
  <admrul id="1">
    <행정규칙일련번호>2100001</행정규칙일련번호>
    <행정규칙ID>410001</행정규칙ID>
    <행정규칙명>문화체육관광부 정보화업무 규정</행정규칙명>
    <발령일자>20211220</발령일자>
    <발령번호>제540호</발령번호>
    <제개정구분명>일부개정</제개정구분명>
    <소관부처명>문화체육관광부</소관부처명>
    <시행일자>20220101</시행일자>
  </admrul>
</AdmRulSearch>
"""

LAW_BODY_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Law>
  <기본정보>
    <법령ID>011357</법령ID>
    <공포일자>20240315</공포일자>
    <공포번호>제20355호</공포번호>
    <법령명_한글>개인정보 보호법</법령명_한글>
    <법령명약칭>개보법</법령명약칭>
    <시행일자>20240915</시행일자>
    <제개정구분>일부개정</제개정구분>
    <소관부처명>개인정보보호위원회</소관부처명>
  </기본정보>
  <조문>
    <조문단위>
      <조문번호>1</조문번호>
      <조문가지번호>0</조문가지번호>
      <조문제목>목적</조문제목>
      <조문내용>제1조(목적) 이 법은 개인정보의 처리 및 보호에 관한 사항을 정함을 목적으로 한다.</조문내용>
      <조문시행일자>20240915</조문시행일자>
      <조문변경여부>N</조문변경여부>
    </조문단위>
    <조문단위>
      <조문번호>29</조문번호>
      <조문가지번호>0</조문가지번호>
      <조문제목>안전성 확보조치</조문제목>
      <조문내용>제29조(안전성 확보조치) 개인정보처리자는 개인정보가 분실·도난·유출·위조·변조 또는 훼손되지 아니하도록 내부 관리계획 수립 등 안전성 확보에 필요한 조치를 하여야 한다.</조문내용>
      <조문시행일자>20240915</조문시행일자>
      <조문변경여부>Y</조문변경여부>
      <항>
        <항번호>1</항번호>
        <항내용>① 개인정보처리자는 다음 각 호의 조치를 하여야 한다.</항내용>
        <호>
          <호번호>1</호번호>
          <호내용>1. 개인정보의 안전한 처리를 위한 내부 관리계획의 수립·시행</호내용>
        </호>
        <호>
          <호번호>2</호번호>
          <호내용>2. 개인정보에 대한 접근 통제 및 접근 권한의 제한 조치</호내용>
        </호>
      </항>
      <항>
        <항번호>2</항번호>
        <항내용>② 제1항에 따른 조치의 세부 내용은 대통령령으로 정한다.</항내용>
      </항>
    </조문단위>
    <조문단위>
      <조문번호>30</조문번호>
      <조문가지번호>0</조문가지번호>
      <조문내용>제30조 삭제 &lt;2020.1.1.&gt;</조문내용>
      <조문시행일자>20200901</조문시행일자>
    </조문단위>
  </조문>
  <부칙>
    <부칙단위>
      <부칙공포일자>20240315</부칙공포일자>
      <부칙공포번호>제20355호</부칙공포번호>
      <부칙내용>이 법은 공포 후 6개월이 경과한 날부터 시행한다.</부칙내용>
    </부칙단위>
  </부칙>
  <별표>
    <별표단위>
      <별표번호>1</별표번호>
      <별표가지번호>0</별표가지번호>
      <별표제목>개인정보 처리 업무</별표제목>
      <별표내용>1. 민원 처리에 관한 업무</별표내용>
    </별표단위>
  </별표>
</Law>
"""

ARTICLE_LOOKUP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<LawJoSub>
  <기본정보>
    <법령ID>011357</법령ID>
    <법령명_한글>개인정보 보호법</법령명_한글>
    <시행일자>20240915</시행일자>
  </기본정보>
  <조문단위>
    <조문번호>29</조문번호>
    <조문가지번호>0</조문가지번호>
    <조문제목>안전성 확보조치</조문제목>
    <조문내용>제29조(안전성 확보조치) 개인정보처리자는 안전성 확보에 필요한 조치를 하여야 한다.</조문내용>
    <조문시행일자>20240915</조문시행일자>
    <조문변경여부>Y</조문변경여부>
    <항>
      <항번호>1</항번호>
      <항내용>① 개인정보처리자는 다음 각 호의 조치를 하여야 한다.</항내용>
      <호><호번호>1</호번호><호내용>1. 내부 관리계획의 수립·시행</호내용></호>
      <호><호번호>2</호번호><호내용>2. 접근 통제</호내용></호>
    </항>
  </조문단위>
</LawJoSub>
"""

THREE_TIER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<LspttnThdCmpService>
  <기본정보>
    <법령ID>011357</법령ID>
    <법령명>개인정보 보호법</법령명>
    <시행일자>20240915</시행일자>
  </기본정보>
  <위임조문삼단비교>
    <법률조문>
      <조번호>29</조번호>
      <조가지번호>0</조가지번호>
      <조제목>안전성 확보조치</조제목>
      <조내용>제29조(안전성 확보조치) 세부 내용은 대통령령으로 정한다.</조내용>
      <시행령조문목록>
        <시행령조문>제30조(안전성 확보조치의 세부 기준) ...</시행령조문>
      </시행령조문목록>
      <시행규칙조문목록>
        <시행규칙조문>제5조(개인정보 영향평가) ...</시행규칙조문>
      </시행규칙조문목록>
    </법률조문>
  </위임조문삼단비교>
</LspttnThdCmpService>
"""

OLD_NEW_XML = """<?xml version="1.0" encoding="UTF-8"?>
<OldAndNewService>
  <구조문_기본정보>
    <법령명>개인정보 보호법</법령명>
    <시행일자>20240915</시행일자>
  </구조문_기본정보>
  <구조문목록>
    <조문><조문번호>1</조문번호><조문내용>제1조(목적) 이 법은 ...</조문내용></조문>
    <조문><조문번호>2</조문번호><조문내용>제2조(정의) 종전 정의</조문내용></조문>
  </구조문목록>
  <신조문목록>
    <조문><조문번호>1</조문번호><조문내용>제1조(목적) 이 법은 ...</조문내용></조문>
    <조문><조문번호>2</조문번호><조문내용>제2조(정의) 새 정의</조문내용></조문>
    <조문><조문번호>3</조문번호><조문내용>제3조(신설) ...</조문내용></조문>
  </신조문목록>
</OldAndNewService>
"""

GENERIC_LIST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<LawAbrvSearch>
  <totalCnt>2</totalCnt>
  <law>
    <법령명한글>개인정보 보호법</법령명한글>
    <법령약칭명>개보법</법령약칭명>
  </law>
  <law>
    <법령명한글>정보통신망 이용촉진 및 정보보호 등에 관한 법률</법령명한글>
    <법령약칭명>정보통신망법</법령약칭명>
  </law>
</LawAbrvSearch>
"""


# ------------------------------------------------------------------
# 가짜 HTTP·API
# ------------------------------------------------------------------
class FakeHttp:
    """HttpClient 대역: target별로 준비된 XML을 돌려준다."""

    def __init__(self, mapping: dict):
        self.mapping = mapping
        self.calls: list[tuple[str, dict]] = []
        self.stats = Stats()

    def get(self, base_url, params, **_kwargs) -> Response:
        self.calls.append((base_url, dict(params)))
        target = params.get("target", "")
        text = self.mapping.get(target, "")
        if isinstance(text, Exception):
            raise text
        return Response(text=text, url=f"{base_url}?{target}", status=200)

    def clear_cache(self) -> None:
        pass


def make_api(mapping: dict) -> tuple[LawApi, FakeHttp]:
    http = FakeHttp(mapping)
    return LawApi("TEST_OC", http), http


class FakeApi:
    """verify 로직 검증용 API 대역(네트워크·XML 없이 결과만 돌려준다)."""

    def __init__(self, searches=None, upcoming=None, history=None, article=None,
                 law_body=None, three_tier=None, delegated=None, deleted=None):
        self.searches = searches or {}          # (name, target) -> SearchResult
        self.upcoming = upcoming or {}          # name -> SearchResult
        self.history = history or {}
        self.article = article or {}
        self.law_body = law_body or {}
        self.three_tier = three_tier or {}
        self.delegated = delegated or {}
        self.deleted = deleted or {}
        self.calls: list[str] = []

    def search_name(self, name, target="law", display=30, search_range=None, nw=None):
        self.calls.append(f"search:{target}:{name}")
        res = self.searches.get((name, target))
        if isinstance(res, Exception):
            raise res
        return res or SearchResult(query=name, target=target, total_count=0, items=[],
                                   error="검색결과 없음")

    def search_upcoming(self, name, lid=None):
        self.calls.append(f"upcoming:{name}")
        return self.upcoming.get(name) or SearchResult(query=name, target="eflaw",
                                                       total_count=0, items=[], error="검색결과 없음")

    def search_history(self, name, lid=None):
        return self.history.get(name) or SearchResult(query=name, target="eflaw",
                                                      total_count=0, items=[], error="검색결과 없음")

    def get_article(self, law_id, article, mst=None):
        from lawcheck.extract import parse_article_label
        parsed = parse_article_label(article)
        key = f"제{parsed['main']}조" + (f"의{parsed['sub']}" if parsed and parsed.get("sub") else "")
        for candidate in (article, key):
            if candidate in self.article:
                return self.article[candidate]
        return {"article": None, "basic": {}, "error": "해당 조문을 확인하지 못했습니다."}

    def get_law(self, **kwargs):
        return self.law_body.get(str(kwargs.get("mst"))) or {"basic": {}, "articles": [],
                                                             "error": "없음"}

    def get_three_tier(self, mst, knd=2):
        return self.three_tier.get(str(mst)) or {"rows": [], "error": "3단비교 자료 없음"}

    def get_delegated(self, mst=None, law_id=None):
        return self.delegated or {"items": [], "error": "없음"}

    def list_deleted(self, query):
        return self.deleted.get(query) or {"items": [], "error": "없음"}

    def list_article_history(self, law_id, jo=None, **kwargs):
        return {"items": [], "error": "없음"}

    def list_appendix(self, law_name, knd=None):
        return {"items": [], "error": "없음"}

    def list_linked_ordinances(self, law_id=None, mst=None):
        return {"items": [], "error": "없음"}


def item(name, **kwargs) -> dict:
    """검색 결과 항목 하나를 만든다."""
    from lawcheck.utils import parse_ymd
    base = {"name": name, "law_id": "", "mst": "", "abbr": "", "change_type": "일부개정",
            "proclaim_date": "", "enforce_date": "", "dept": "", "url": "", "law_type": "법률"}
    base.update(kwargs)
    base["enforce_ymd"] = parse_ymd(base["enforce_date"])
    base["target"] = "law"
    return base


def search_result(name, items, target="law", error=None) -> SearchResult:
    return SearchResult(query=name, target=target, total_count=len(items), items=items, error=error)


@pytest.fixture
def law_body_dict():
    from lawcheck.xmlparse import parse_law_body
    return parse_law_body(LAW_BODY_XML)


@pytest.fixture
def article_dict():
    from lawcheck.xmlparse import parse_article_lookup
    return parse_article_lookup(ARTICLE_LOOKUP_XML)["article"]
