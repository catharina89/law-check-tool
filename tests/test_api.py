# -*- coding: utf-8 -*-
import pytest

from conftest import (
    ARTICLE_LOOKUP_XML, LAW_BODY_XML, LAW_SEARCH_XML, OLD_NEW_XML, THREE_TIER_XML, FakeHttp,
)
from lawcheck.api import LawApi
from lawcheck.httpclient import ApiError


def api_with(mapping) -> tuple[LawApi, FakeHttp]:
    http = FakeHttp(mapping)
    return LawApi("TEST_OC", http), http


def test_search_caps_display_and_passes_nw():
    api, http = api_with({"eflaw": LAW_SEARCH_XML})
    res = api.search_upcoming("개인정보 보호법", lid="011357")
    assert res.items
    _, params = http.calls[-1]
    assert params["target"] == "eflaw"
    assert params["nw"] == "2"
    assert int(params["display"]) <= 100


def test_search_body_keyword_uses_search2():
    api, http = api_with({"law": LAW_SEARCH_XML})
    api.search_body_keyword("문화정보화 전담기관")
    _, params = http.calls[-1]
    assert params["search"] == "2"
    assert params["query"] == "문화정보화 전담기관"


def test_search_requires_oc():
    api = LawApi("", FakeHttp({}))
    with pytest.raises(ApiError) as err:
        api.search(query="민법")
    assert err.value.kind == "config"


def test_get_law_uses_eflaw_when_ef_yd_given():
    api, http = api_with({"eflaw": LAW_BODY_XML})
    body = api.get_law(mst="283333", ef_yd="20240915")
    assert body["law_name"] == "개인정보 보호법"
    _, params = http.calls[-1]
    assert params["target"] == "eflaw"
    assert params["efYd"] == "20240915"


def test_get_law_uses_law_target_without_ef_yd():
    api, http = api_with({"law": LAW_BODY_XML})
    api.get_law(mst="283333")
    _, params = http.calls[-1]
    assert params["target"] == "law"
    assert "efYd" not in params or params["efYd"] is None


def test_get_article_lawjosub():
    api, http = api_with({"lawjosub": ARTICLE_LOOKUP_XML})
    out = api.get_article("011357", "제29조")
    assert out["article"]["no"] == "제29조"
    _, params = http.calls[-1]
    assert params["target"] == "lawjosub"
    assert params["JO"] == "002900"


def test_get_article_falls_back_to_law_body():
    api, _http = api_with({"lawjosub": "<Response><result>조회 실패</result></Response>",
                           "law": LAW_BODY_XML})
    out = api.get_article("011357", "제29조")
    assert out["article"] is not None
    assert out.get("fallback") is True
    assert out["article"]["title"] == "안전성 확보조치"


def test_get_article_rejects_bad_article():
    api, _ = api_with({})
    with pytest.raises(ApiError):
        api.get_article("011357", "스물아홉조")


def test_three_tier_and_old_new_params():
    api, http = api_with({"thdCmp": THREE_TIER_XML, "oldAndNew": OLD_NEW_XML})
    tier = api.get_three_tier("283333", knd=1)
    assert tier["rows"]
    _, params = http.calls[-1]
    assert params["knd"] == "1"

    pairs = api.get_old_new("283333")
    assert pairs["pairs"]
    _, params = http.calls[-1]
    assert params["target"] == "oldAndNew"


def test_generic_list_endpoints():
    payload = """<Root><law><법령명한글>가법</법령명한글><별표명>별표 1</별표명></law></Root>"""
    api, _http = api_with({"licbyl": payload, "datDel": payload, "lsAbrv": payload,
                           "lsJoHstInf": payload, "lsHstInf": payload, "lnkLs": payload,
                           "lsDelegated": payload})
    assert api.list_appendix("가법")["items"][0]["name"] == "가법"
    assert api.list_deleted("없는법")["items"]
    assert api.list_abbreviations("가법")["items"]
    assert api.list_article_history("011357")["items"]
    assert api.list_law_history("20241201")["items"]
    assert api.list_linked_ordinances(law_id="011357")["items"]
    assert api.get_delegated(mst="283333")["items"]


def test_diagnose_without_oc():
    api = LawApi("", FakeHttp({}))
    diag = api.diagnose()
    assert diag["ok"] is False
    assert diag["kind"] == "config"


def test_diagnose_success():
    api, _ = api_with({"law": LAW_SEARCH_XML})
    diag = api.diagnose()
    assert diag["ok"] is True
    assert "개인정보 보호법" in diag["message"]


def test_diagnose_auth_error():
    api, _ = api_with({"law": ApiError("auth", "인증 거부")})
    diag = api.diagnose()
    assert diag["ok"] is False
    assert diag["kind"] == "auth"


def test_open_law_url():
    api, _ = api_with({})
    assert "lsInfoP" in api.open_law_url(None, "283333")


def test_get_article_selects_requested_article_from_multi_article_response():
    multi = """<?xml version="1.0" encoding="UTF-8"?>
<Law><조문>
  <조문단위><조문번호>1</조문번호><조문내용>제1조(목적) ...</조문내용></조문단위>
  <조문단위><조문번호>29</조문번호><조문제목>안전성 확보조치</조문제목>
    <조문내용>제29조(안전성 확보조치) ...</조문내용>
    <항><항번호>1</항번호><항내용>① ...</항내용></항></조문단위>
</조문></Law>"""
    api, _ = api_with({"lawjosub": multi})
    out = api.get_article("011357", "제29조")
    assert out["article"]["no"] == "제29조"
    assert out["article"]["title"] == "안전성 확보조치"
