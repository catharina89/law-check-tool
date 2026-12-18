# -*- coding: utf-8 -*-
from lawcheck import extract as E


def test_normalize_name_removes_spaces_and_dots():
    assert E.normalize_name("개인정보 보호법") == "개인정보보호법"
    assert E.normalize_name("정보통신망 이용촉진·정보보호 등에 관한 법률") == \
        E.normalize_name("정보통신망 이용촉진 및 정보보호 등에 관한 법률").replace("및", "")


def test_clean_law_name():
    assert E.clean_law_name("「개인정보 보호법」") == "개인정보 보호법"
    assert E.clean_law_name("1. 개인정보 보호법 제29조") == "개인정보 보호법"
    assert E.clean_law_name("전자정부법(이하 '전자정부법')") == "전자정부법"
    assert E.clean_law_name("개인정보 보호법을") == "개인정보 보호법"


def test_looks_like_law_filters_sentences():
    assert E.looks_like_law("개인정보 보호법")
    assert E.looks_like_law("국가를 당사자로 하는 계약에 관한 법률 시행령")
    assert not E.looks_like_law("평가 기준 및 방법")
    assert not E.looks_like_law("개인정보 보호법 제29조")
    assert not E.looks_like_law("수행자")
    assert not E.looks_like_law("이 법")


def test_extract_law_names_brackets_and_dedup():
    text = """
    1. 「개인정보 보호법」
    2. 「정보통신망 이용촉진 및 정보보호 등에 관한 법률」
    3. 「개인정보보호법」  ← 공백만 다른 중복
    4. 「전자정부법」 제45조
    """
    names = E.extract_law_names(text)
    assert names == ["개인정보 보호법", "정보통신망 이용촉진 및 정보보호 등에 관한 법률", "전자정부법"]


def test_extract_law_names_from_plain_lines():
    text = "관련 법령\n개인정보 보호법\n전자정부법\n지능정보화 기본법\n"
    names = E.extract_law_names(text)
    assert "개인정보 보호법" in names
    assert "전자정부법" in names


def test_extract_citations_with_hang_ho_mok():
    text = "「개인정보 보호법」 제29조 제1항 제2호에 따른 조치를 하여야 한다."
    cites = E.extract_citations(text)
    assert len(cites) == 1
    c = cites[0]
    assert c["law"] == "개인정보 보호법"
    assert c["label"] == "제29조제1항제2호"
    assert c["hang"] == 1 and c["ho"] == 2
    assert c["bracketed"] is True


def test_extract_citations_circled_hang():
    cites = E.extract_citations("「민법」 제750조①에 따라")
    assert cites and cites[0]["hang"] == 1


def test_extract_citations_same_law():
    text = "「전자정부법」 제45조 및 같은 법 제46조에서 정한 사항"
    cites = E.extract_citations(text)
    labels = {c["article"] for c in cites}
    assert labels == {"제45조", "제46조"}
    assert all(c["law"] == "전자정부법" for c in cites)


def test_extract_citations_with_decree_suffix():
    cites = E.extract_citations("「개인정보 보호법」 시행령 제30조")
    assert cites[0]["law"] == "개인정보 보호법 시행령"


def test_extract_citations_unbracketed():
    cites = E.extract_citations("본 사업은 개인정보 보호법 제29조를 준수한다.")
    assert cites, "낫표 없는 인용도 추출되어야 한다"
    assert cites[0]["law"] == "개인정보 보호법"
    assert cites[0]["bracketed"] is False


def test_extract_citations_range():
    cites = E.extract_citations("「전자정부법」 제5조부터 제7조까지의 규정")
    assert [c["article"] for c in cites] == ["제5조", "제6조", "제7조"]


def test_extract_citations_article_with_sub():
    cites = E.extract_citations("「문화예술진흥법」 제41조의2 제1항")
    assert cites[0]["article"] == "제41조의2"
    assert cites[0]["hang"] == 1
    assert cites[0]["label"] == "제41조의2제1항"


def test_extract_law_article_pairs_legacy_shape():
    pairs = E.extract_law_article_pairs("「전자정부법」 제45조")
    assert set(pairs[0]) == {"law", "article", "context"}


def test_parse_article_label_variants():
    assert E.parse_article_label("제29조")["label"] == "제29조"
    assert E.parse_article_label("제10조의2")["sub"] == 2
    assert E.parse_article_label("제29조제1항제2호")["ho"] == 2
    assert E.parse_article_label("제3조 제2항 각 호")["ho"] == "각호"
    assert E.parse_article_label("제5조 제1항 가목")["mok"] == "가"
    assert E.parse_article_label("제5조 3항 1호")["hang"] == 3
    assert E.parse_article_label("아무 내용") is None


def test_article_to_jo_code():
    assert E.article_to_jo_code("제2조") == "000200"
    assert E.article_to_jo_code("제10조의2") == "001002"
    assert E.article_to_jo_code({"main": 29, "sub": 0}) == "002900"
    # 항·호가 붙어 있어도 조 단위 코드로 변환한다(JO는 조 단위)
    assert E.article_to_jo_code("제2조 제1항") == "000200"
    try:
        E.article_to_jo_code("조문 아님")
    except ValueError:
        pass
    else:
        raise AssertionError("해석 불가 입력은 ValueError여야 한다")


def test_extract_annex_refs():
    refs = E.extract_annex_refs("「개인정보 보호법」 별표 3 및 별표 3의2, 별지 제1호 서식")
    labels = [r["label"] for r in refs]
    assert "별표 3" in labels and "별표 3의2" in labels
    assert any("별지" in lab for lab in labels)
    assert refs[0]["law"] == "개인정보 보호법"


def test_resolve_alias_and_rename():
    hint = E.resolve_alias_or_rename("정보통신망법")
    assert hint["kind"] == "alias"
    assert hint["target"] == "정보통신망 이용촉진 및 정보보호 등에 관한 법률"

    renamed = E.resolve_alias_or_rename("국가정보화기본법")
    assert renamed["kind"] == "rename"
    assert renamed["target"] == "지능정보화 기본법"

    suffix = E.resolve_alias_or_rename("정보통신망법 시행령")
    assert suffix["target"].endswith("시행령")

    assert E.resolve_alias_or_rename("개인정보 보호법2") is None


def test_abolition_hint():
    hint = E.abolition_hint("전기통신기본법")
    assert hint and "폐지" in hint["note"]
    assert E.abolition_hint("개인정보 보호법") is None


def test_guess_gubun():
    assert E.guess_gubun("개인정보 보호법") == "법령"
    assert E.guess_gubun("개인정보 보호법 시행령") == "법령"
    assert E.guess_gubun("문화체육관광부 정보화업무 규정") == "법령"
    assert E.guess_gubun("문화체육관광부 훈령") == "행정규칙"
    assert E.guess_gubun("서울특별시 개인정보 보호 조례") == "자치법규"


def test_sub_law_names():
    assert E.sub_law_names("개인정보 보호법") == {
        "시행령": "개인정보 보호법 시행령", "시행규칙": "개인정보 보호법 시행규칙"}
    sub = E.sub_law_names("개인정보 보호법 시행령")
    assert sub["법률"] == "개인정보 보호법"
    assert sub["시행규칙"] == "개인정보 보호법 시행규칙"


def test_delegation_signals():
    assert "시행령" in E.delegation_signals("세부 사항은 대통령령으로 정한다.")
    assert "시행규칙" in E.delegation_signals("보건복지부령으로 정하는 바에 따른다.")
    assert E.delegation_signals("아무 위임 없음") == []


def test_mention_info_counts_and_snippet():
    text = "「개인정보 보호법」에 따른다. 개인정보 보호법 제29조도 적용된다."
    count, snippet = E.mention_info(text, "개인정보 보호법")
    assert count == 2
    assert "제29조" in snippet


def test_extract_annex_refs_does_not_borrow_distant_law():
    text = ("「클라우드컴퓨팅법」을 고려한다. 산출물 목록은 다음과 같다. "
            "3.1 결과보고서 1부 (별표 2 참조)")
    refs = E.extract_annex_refs(text)
    assert refs[0]["law"] == ""
    assert refs[0]["label"] == "별표 2"


def test_sample_document_extraction():
    labels = {c["label"] for c in E.extract_citations(
        "「개인정보 보호법」 제29조 제1항 제2호, 「전자정부법」 제45조 및 같은 법 제46조")}
    assert labels == {"제29조제1항제2호", "제45조", "제46조"}
