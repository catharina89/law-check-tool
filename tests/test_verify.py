# -*- coding: utf-8 -*-
from conftest import FakeApi, item, search_result
from lawcheck.httpclient import ApiError
from lawcheck.utils import today_kst
from lawcheck.verify import (
    check_article, check_name, diff_versions, law_system, resolve_law, upcoming_changes,
    verify_names,
)

IP_LAW = "개인정보 보호법"


def ip_item(**kw):
    base = dict(law_id="011357", mst="283333", change_type="일부개정",
                proclaim_date="20240315", enforce_date="20240915", dept="개인정보보호위원회",
                url="https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=283333")
    base.update(kw)
    return item(IP_LAW, **base)


def api_found(**kw):
    return FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item(**kw)])})


# ------------------------------------------------------------------
# 명칭
# ------------------------------------------------------------------
def test_check_name_ok():
    res = check_name(api_found(), IP_LAW)
    assert res.status == "ok"
    assert res.official_name == IP_LAW
    assert res.law_id == "011357"
    assert "일치" in res.note


def test_check_name_alias_hint():
    official = "정보통신망 이용촉진 및 정보보호 등에 관한 법률"
    api = FakeApi(searches={(official, "law"): search_result(official, [item(official)])})
    res = check_name(api, "정보통신망법")
    assert res.status == "alias"
    assert res.official_name == official


def test_check_name_rename_hint():
    official = "지능정보화 기본법"
    api = FakeApi(searches={(official, "law"): search_result(official, [item(official)])})
    res = check_name(api, "국가정보화기본법")
    assert res.status == "renamed"
    assert "제명" in res.label


def test_check_name_matched_by_abbr():
    # 내장 사전에 없는 약칭은 검색 결과의 법령약칭명으로 맞춘다
    official = "가상문화진흥 기본법"
    api = FakeApi(searches={("가문기법", "law"): search_result("가문기법", [
        item(official, abbr="가문기법")])})
    res = check_name(api, "가문기법")
    assert res.status == "alias"
    assert res.matched_by_abbr is True
    assert res.official_name == official


def test_check_name_upcoming_sorted():
    today = today_kst()
    soon = f"{today.year + 1}0101"
    later = f"{today.year + 2}0101"
    upcoming = search_result("upcoming", [
        item(IP_LAW, enforce_date=later, proclaim_no="제2호"),
        item(IP_LAW, enforce_date=soon, proclaim_no="제1호"),
    ], target="eflaw")
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  upcoming={IP_LAW: upcoming})
    res = check_name(api, IP_LAW, check_upcoming=True)
    assert len(res.upcoming) == 2
    assert res.upcoming_earliest.strftime("%Y%m%d") == soon
    assert "시행 예정" in res.note


def test_check_name_mismatch_with_suggestions():
    api = FakeApi(searches={("개인정보보호법률", "law"): search_result(
        "개인정보보호법률", [item("개인정보 보호법"), item("개인정보 보호법 시행령")])})
    res = check_name(api, "개인정보보호법률")
    assert res.status == "mismatch"
    assert res.suggestions
    assert "유사 후보" in res.note


def test_check_name_notfound():
    res = check_name(FakeApi(), "존재하지 않는 가상법")
    assert res.status == "notfound"
    assert "폐지로 단정" in res.note


def test_check_name_abolished_by_deleted_list():
    api = FakeApi(deleted={"없어진법": {"items": [{"name": "없어진법"}]}})
    res = check_name(api, "없어진법")
    assert res.status == "abolished"
    assert "삭제" in res.note


def test_check_name_known_abolished():
    res = check_name(FakeApi(), "전기통신기본법")
    assert res.status == "abolished"
    assert "폐지" in res.note


def test_check_name_api_error():
    api = FakeApi(searches={(IP_LAW, "law"): ApiError("auth", "인증 거부")})
    res = check_name(api, IP_LAW)
    assert res.status == "error"
    assert "LAW_API_OC" in res.note


def test_resolve_law_corrects_gubun():
    official = "문화체육관광부 정보화업무 규정"
    api = FakeApi(searches={(official, "law"): search_result(official, [], error="검색결과 없음"),
                            (official, "admrul"): search_result(official, [item(official)], target="admrul")})
    res = resolve_law(api, official, "법령")
    assert res["matched_target"] == "admrul"
    assert res["corrected_to"] == "행정규칙"


def test_resolve_law_counts_rows():
    res = resolve_law(api_found(), IP_LAW, "법령")
    assert res["name_matches"] is True
    assert res["attempts"]


def test_verify_names_with_document_mentions():
    text = "「개인정보 보호법」 제29조. 개인정보 보호법 제30조도 있다."
    checks = verify_names(api_found(), [(IP_LAW, "법령")], text=text)
    assert len(checks) == 1
    assert checks[0].mentions == 2
    assert "제29조" in checks[0].context


def test_verify_names_progress_callback():
    seen = []
    api = api_found()
    verify_names(api, [(IP_LAW, "법령"), ("없는법", "법령")],
                 progress=lambda d, t, m: seen.append((d, t)))
    assert seen[-1][0] == 2 and seen[-1][1] == 2


# ------------------------------------------------------------------
# 조문
# ------------------------------------------------------------------
def article_payload(article):
    return {"article": article, "basic": {"법령명_한글": IP_LAW}, "error": None}


def test_check_article_ok(article_dict):
    art = dict(article_dict)
    art["changed"] = "N"
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  article={"제29조": article_payload(art)})
    res = check_article(api, IP_LAW, "제29조 제1항")
    assert res.status == "ok"
    assert res.hang_verified == "제1항 확인"
    assert res.article_no == "제29조"


def test_check_article_changed(article_dict):
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  article={"제29조": article_payload(article_dict)})
    res = check_article(api, IP_LAW, "제29조")
    assert res.status == "changed"
    assert "변경" in res.label


def test_check_article_deleted(article_dict):
    art = dict(article_dict)
    art["deleted"] = True
    art["content"] = "제29조 삭제 <2020.1.1.>"
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  article={"제29조": article_payload(art)})
    res = check_article(api, IP_LAW, "제29조")
    assert res.status == "deleted"


def test_check_article_hang_mismatch(article_dict):
    art = dict(article_dict)
    art["changed"] = "N"
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  article={"제29조": article_payload(art)})
    res = check_article(api, IP_LAW, "제29조 제9항")
    assert res.status == "mismatch"
    assert "제9항" in res.note


def test_check_article_ho_mismatch(article_dict):
    art = dict(article_dict)
    art["changed"] = "N"
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  article={"제29조": article_payload(art)})
    res = check_article(api, IP_LAW, "제29조 제1항 제7호")
    assert res.status == "mismatch"
    assert "제7호" in res.note


def test_check_article_law_not_found():
    res = check_article(FakeApi(), "없는법", "제1조")
    assert res.status == "nohit"
    assert "법령" in res.label


def test_check_article_admrul_not_supported():
    official = "문화체육관광부 정보화업무 규정"
    api = FakeApi(searches={(official, "law"): search_result(official, [], error="검색결과 없음"),
                            (official, "admrul"): search_result(official, [item(official)], target="admrul")})
    res = check_article(api, official, "제7조")
    assert res.status == "nohit"
    assert "지원하지 않" in res.note


def test_check_article_bad_format():
    res = check_article(FakeApi(), IP_LAW, "스물아홉조")
    assert res.status == "error"
    assert "형식" in res.note


# ------------------------------------------------------------------
# 체계·연혁·신구 비교
# ------------------------------------------------------------------
def test_law_system_nodes():
    decree = f"{IP_LAW} 시행령"
    rule = f"{IP_LAW} 시행규칙"
    api = FakeApi(
        searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()]),
                  (decree, "law"): search_result(decree, [item(decree, enforce_date="20240101")]),
                  (rule, "law"): search_result(rule, [], error="검색결과 없음")},
        three_tier={"283333": {"rows": [{"article": "제29조", "law_text": "…", "decree_text": "…",
                                         "rule_text": "", "title": "", "admin_rule": ""}],
                               "error": None}},
    )
    out = law_system(api, IP_LAW)
    roles = {n["role"]: n for n in out["nodes"]}
    assert roles["법률"]["status"] == "확인"
    assert roles["시행령"]["status"] == "확인"
    assert roles["시행규칙"]["status"] == "검색 안 됨"
    assert out["delegation"][0]["article"] == "제29조"


def test_law_system_unknown_law():
    out = law_system(FakeApi(), "없는법")
    assert out["error"]


def test_upcoming_changes_sorted():
    soon = f"{today_kst().year + 1}0601"
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  upcoming={IP_LAW: search_result("u", [item(IP_LAW, enforce_date=soon)], target="eflaw")})
    out = upcoming_changes(api, IP_LAW)
    assert out["items"] and out["items"][0]["enforce_date"] == soon


def test_diff_versions():
    prev_articles = [
        {"no": "제1조", "text": "제1조(목적) 종전"},
        {"no": "제2조", "text": "제2조(정의) 그대로"},
        {"no": "제3조", "text": "제3조(삭제될 조문)"},
    ]
    cur_articles = [
        {"no": "제1조", "text": "제1조(목적) 새 목적"},
        {"no": "제2조", "text": "제2조(정의) 그대로"},
        {"no": "제4조", "text": "제4조(신설)"},
    ]
    api = FakeApi(
        searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
        history={IP_LAW: search_result("h", [
            item(IP_LAW, mst="283333", enforce_date="20991231"),
            item(IP_LAW, mst="111111", enforce_date="20200101"),
        ], target="eflaw")},
        law_body={"283333": {"basic": {"시행일자": "20240915"}, "articles": cur_articles},
                  "111111": {"basic": {}, "articles": prev_articles}},
    )
    out = diff_versions(api, IP_LAW)
    assert out["error"] == ""
    assert out["counts"]["변경"] == 1
    assert out["counts"]["신설"] == 1
    assert out["counts"]["삭제"] == 1
    kinds = {c["조문"]: c["구분"] for c in out["changes"]}
    assert kinds["제1조"] == "변경"
    assert kinds["제4조"] == "신설"
    assert kinds["제3조"] == "삭제"


def test_diff_versions_no_history():
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])})
    out = diff_versions(api, IP_LAW)
    assert out["error"]


# ------------------------------------------------------------------
# 문서 종합 분석 · 신구법 대조표
# ------------------------------------------------------------------
def test_analyze_document_counts(article_dict):
    art = dict(article_dict)
    art["changed"] = "N"
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  article={"제29조": article_payload(art)})
    text = "「개인정보 보호법」 제29조 제1항 제1호에 따른다. 별표 2 참조."
    from lawcheck.verify import analyze_document
    out = analyze_document(api, text)
    assert out["stats"]["법령명"] == 1
    assert out["stats"]["인용 조문"] == 1
    assert out["stats"]["검증 조문"] == 1
    assert out["stats"]["별표 인용"] == 1
    assert out["names"][0].status == "ok"
    assert out["articles"][0].status == "ok"


def test_analyze_document_without_articles():
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])})
    from lawcheck.verify import analyze_document
    out = analyze_document(api, "「개인정보 보호법」", verify_citation_articles=False)
    assert out["articles"] == []
    assert out["stats"]["법령명"] == 1


def test_old_new_table_unknown_law():
    from lawcheck.verify import old_new_table
    out = old_new_table(FakeApi(), "없는법")
    assert out["error"]
    assert out["pairs"] == []


def test_old_new_table_with_api():
    from conftest import OLD_NEW_XML
    from lawcheck.api import LawApi
    from lawcheck.verify import old_new_table

    class HttpStub:
        def get(self, base, params, **kw):
            from lawcheck.httpclient import Response
            return Response(text=OLD_NEW_XML, url="u")

    api = LawApi("OC", HttpStub())
    api.search_name = lambda name, target="law", **kw: search_result(IP_LAW, [ip_item()])
    out = old_new_table(api, IP_LAW)
    assert out["pairs"]
    assert out["official_name"] == IP_LAW


def test_article_without_hang_structure_is_not_mismatch():
    from lawcheck.verify import classify_article
    art = {"no": "제5조", "content": "제5조(적용범위) 이 법은 ...", "changed": "N", "hang": [], "deleted": False}
    status, _label, _note, verified = classify_article(art, {"main": 5, "sub": None, "hang": 1, "ho": None})
    assert status == "ok"
    assert "구조 정보 없음" in verified


def test_article_ho_only_check():
    from lawcheck.verify import classify_article
    art = {"no": "제5조", "content": "제5조 ...", "changed": "N", "deleted": False,
           "hang": [{"no": "1", "text": "", "ho": [{"no": "1", "text": ""}]}]}
    status, _label, _note, verified = classify_article(art, {"main": 5, "sub": None, "hang": None, "ho": 1})
    assert status == "ok"
    assert "제1호 확인" in verified


def test_verify_names_survives_unexpected_exception():
    class Boom:
        def search_name(self, *args, **kwargs):
            raise RuntimeError("boom")

    from lawcheck.verify import verify_names
    checks = verify_names(Boom(), [("가상법", "법령")])
    assert len(checks) == 1
    assert checks[0].status == "error"
    assert "boom" in checks[0].note


def test_verify_articles_survives_unexpected_exception():
    class Boom:
        def search_name(self, *args, **kwargs):
            raise RuntimeError("boom")

    from lawcheck.verify import verify_articles
    checks = verify_articles(Boom(), [{"law": "가상법", "article": "제1조"}])
    assert len(checks) == 1
    assert checks[0].status == "error"


def test_check_article_returns_matched_hang_text(article_dict):
    api = FakeApi(searches={(IP_LAW, "law"): search_result(IP_LAW, [ip_item()])},
                  article={"제29조": article_payload(article_dict)})
    res = check_article(api, IP_LAW, "제29조 제1항 제2호")
    assert "제1항 제2호" in res.matched_text
    assert "접근 통제" in res.matched_text
    row = res.to_row()
    assert row["인용 항·호 내용"]
