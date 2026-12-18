# -*- coding: utf-8 -*-
import io

import pandas as pd
from openpyxl import load_workbook

from conftest import FakeApi, item, search_result
from lawcheck import report as R
from lawcheck.verify import ArticleCheck, NameCheck, check_name


def sample_names():
    ok = NameCheck(input_name="개인정보 보호법", gubun="법령", status="ok", label="✅ 명칭 일치",
                   official_name="개인정보 보호법", enforce_date="20240915",
                   proclaim_date="20240315", dept="개인정보보호위원회",
                   url="https://www.law.go.kr/x", note="일치합니다.")
    bad = NameCheck(input_name="없는법", gubun="법령", status="notfound", label="⚠️ 검색결과 없음",
                    note="검색 결과 없음 | 파이프 문자", mentions=1, context="문맥")
    return [ok, bad]


def sample_articles():
    return [
        ArticleCheck(law_input="개인정보 보호법", article_input="제29조", status="ok",
                     label="✅ 조문 확인", official_name="개인정보 보호법", article_no="제29조",
                     title="안전성 확보조치", effective_date="20240915",
                     text="제29조(안전성 확보조치) ...", note="확인됨"),
        ArticleCheck(law_input="개인정보 보호법", article_input="제99조", status="deleted",
                     label="⛔ 삭제된 조문", official_name="개인정보 보호법", article_no="제99조",
                     note="삭제된 조문입니다."),
    ]


def test_names_dataframe_columns():
    df = R.names_dataframe(sample_names())
    assert "입력 명칭" in df.columns
    assert "검사 결과" in df.columns
    assert len(df) == 2


def test_articles_dataframe_columns():
    df = R.articles_dataframe(sample_articles())
    assert "조문 검증 결과" in df.columns
    assert df.iloc[0]["조문"] == "제29조"


def test_empty_dataframes():
    assert R.names_dataframe([]).empty
    assert R.articles_dataframe([]).empty


def test_excel_multi_sheet_with_status_colors():
    names = sample_names()
    articles = sample_articles()
    sheets = {
        "요약": R.summary_dataframe(R.summary_rows(names, articles, "제안요청서.hwp")),
        "법령검토결과": R.names_dataframe(names),
        "조문검증": R.articles_dataframe(articles),
        "시행예정개정": R.upcoming_dataframe([]),
    }
    data = R.to_excel(sheets)
    assert data[:2] == b"PK"
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["요약", "법령검토결과", "조문검증", "시행예정개정"]
    ws = wb["법령검토결과"]
    assert ws.freeze_panes == "A2"
    assert ws["A1"].value == "입력 명칭"
    assert ws["A1"].fill.fgColor.rgb.endswith("1F3864")
    # 상태 셀은 버킷 색으로 채워진다
    status_idx = [c.value for c in ws[1]].index("검사 결과") + 1
    assert ws.cell(row=2, column=status_idx).fill.fgColor.rgb.endswith("D1FAE5")


def test_excel_formula_injection_is_text():
    nc = NameCheck(input_name="=HYPERLINK(\"http://x\")", status="ok", label="✅ 명칭 일치")
    data = R.to_excel({"법령검토결과": R.names_dataframe([nc])})
    wb = load_workbook(io.BytesIO(data))
    cell = wb["법령검토결과"]["A2"]
    assert cell.data_type == "s"


def test_csv_has_bom_and_guard():
    df = pd.DataFrame({"a": ["=cmd()", "정상"]})
    data = R.to_csv(df)
    assert data.startswith(b"\xef\xbb\xbf")
    assert "'=cmd()" in data.decode("utf-8-sig")


def test_markdown_report_sections():
    names = sample_names()
    articles = sample_articles()
    md = R.build_markdown(names, articles, source="제안요청서.hwp",
                          upcoming=[item("개인정보 보호법", enforce_date="20270101")])
    assert "# " in md
    assert "## 1. 요약" in md
    assert "## 2. 조치가 필요한 항목" in md
    assert "## 3. 전체 검사 결과" in md
    assert "## 4. 인용 조문 검증" in md
    assert "## 5. 시행 예정 개정" in md
    assert "제안요청서.hwp" in md
    assert "\\|" in md              # 표 안의 파이프 문자 이스케이프
    assert "law.go.kr" in md


def test_html_report_is_standalone_and_escaped():
    nc = NameCheck(input_name="<script>alert(1)</script>", status="ok", label="✅ 명칭 일치")
    html = R.build_html([nc], [], source="문서<>&")
    assert html.startswith("<!doctype html>")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "문서&lt;&gt;&amp;" in html


def test_json_export_serialises_dates():
    payload = {"meta": R.report_meta("x"), "names": [{"d": __import__("datetime").date(2026, 1, 1)}]}
    data = R.to_json(payload)
    assert b"2026-01-01" in data


def test_system_and_delegation_dataframes():
    nodes = [{"role": "법률", "name": "개인정보 보호법", "status": "확인", "enforce_date": "20240915"}]
    assert R.system_dataframe(nodes).iloc[0]["단계"] == "법률"
    rows = [{"article": "제29조", "law_text": "a" * 500, "decree_text": "b", "rule_text": "", "title": "t"}]
    df = R.delegation_dataframe(rows)
    assert df.iloc[0]["조문"] == "제29조"
    changes = [{"조문": "제1조", "구분": "변경", "현행": "새", "이전": "구"}]
    assert R.diff_dataframe(changes).iloc[0]["구분"] == "변경"


def test_summary_rows_contain_disclaimer():
    rows = R.summary_rows(sample_names(), sample_articles(), "문서")
    assert any("유의사항" in r[0] for r in rows)
    assert any("참고용" in r[1] for r in rows)


def test_report_from_real_check_result():
    api = FakeApi(searches={("개인정보 보호법", "law"): search_result(
        "개인정보 보호법", [item("개인정보 보호법", enforce_date="20240915")])})
    res = check_name(api, "개인정보 보호법")
    md = R.build_markdown([res], [], source="테스트")
    assert "✅ 명칭 일치" in md


def test_bucket_of_label_variants():
    from lawcheck.report import _bucket_of_label
    assert _bucket_of_label("✅ 명칭 일치") == "ok"
    assert _bucket_of_label("⚠️ 검색결과 없음") == "notfound"
    assert _bucket_of_label("ok") == "ok"
    assert _bucket_of_label("확인") == "ok"
    assert _bucket_of_label("검색 안 됨") == "notfound"
    assert _bucket_of_label("알 수 없음") == ""


def test_system_sheet_colors_only_known_status():
    nodes = [{"role": "법률", "name": "개인정보 보호법", "status": "확인"},
             {"role": "시행령", "name": "개인정보 보호법 시행령", "status": "검색 안 됨"},
             {"role": "시행규칙", "name": "개인정보 보호법 시행규칙", "status": "알 수 없음"}]
    data = R.to_excel({"법령체계": R.system_dataframe(nodes)})
    wb = load_workbook(io.BytesIO(data))
    ws = wb["법령체계"]
    status_idx = [c.value for c in ws[1]].index("확인 결과") + 1
    assert ws.cell(row=2, column=status_idx).fill.fgColor.rgb.endswith("D1FAE5")
    assert ws.cell(row=3, column=status_idx).fill.fgColor.rgb.endswith("FEF3C7")
    # 모르는 상태는 칠하지 않는다
    assert not str(ws.cell(row=4, column=status_idx).fill.fgColor.rgb or "").endswith(("D1FAE5", "FEF3C7"))


def test_markdown_and_html_with_system_and_diff():
    names = sample_names()
    system = {"nodes": [{"role": "법률", "name": "개인정보 보호법", "status": "확인"}],
              "delegation": [{"article": "제29조", "law_text": "a", "decree_text": "b"}]}
    diff = {"current": {"enforce_date": "20240915", "article_count": 10},
            "previous": {"enforce_date": "20230101", "article_count": 9},
            "changes": [{"조문": "제1조", "구분": "변경", "현행": "새", "이전": "구"}]}
    md = R.build_markdown(names, [], source="문서", system=system, diff=diff)
    assert "## 6. 법령 체계" in md
    assert "### 위임조문 3단비교" in md
    assert "## 7. 신구 조문 비교" in md
    html = R.build_html(names, [], source="문서", system=system, diff=diff)
    assert "법령 체계" in html and "신구 조문 비교" in html


def test_html_report_has_visual_summary():
    html = R.build_html(
        sample_names(), sample_articles(), source="문서",
        upcoming=[item("개인정보 보호법", enforce_date="20270101")],
        citations=[{"law": "개인정보 보호법", "label": "제29조"}],
        diff={"changes": [{"조문": "제2조", "구분": "변경", "이전": "구", "현행": "새"}]},
    )
    assert "<!doctype html>" in html
    assert "lc-kpi-grid" in html          # 요약 KPI 카드
    assert "lc-bar-row" in html           # 상태 분포 막대
    assert "lc-diff-card" in html         # 신구 Diff 카드
    assert "lc-ins" in html and "lc-del" in html


def test_markdown_with_partial_diff_does_not_crash():
    diff = {"changes": [{"조문": "제1조", "구분": "변경", "현행": "새", "이전": "구"}]}
    md = R.build_markdown([], [], source="x", diff=diff)
    assert "신구 조문 비교" in md
