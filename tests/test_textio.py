# -*- coding: utf-8 -*-
import io
import zipfile

from lawcheck.textio import (
    clean_text, detect_encoding, document_stats, looks_like_proposal, merge_documents,
    read_document, split_sentences,
)


def test_plain_txt_utf8():
    doc = read_document("요청서.txt", "「개인정보 보호법」 제29조".encode("utf-8"))
    assert doc.ok
    assert doc.encoding.startswith("utf-8")
    assert "개인정보 보호법" in doc.text


def test_plain_txt_cp949():
    raw = "「전자정부법」 제45조".encode("cp949")
    doc = read_document("요청서.txt", raw)
    assert doc.ok
    assert "전자정부법" in doc.text
    assert doc.encoding in ("cp949", "euc-kr")


def test_utf8_bom_detected():
    text, enc = detect_encoding("\ufeff가나다".encode("utf-8"))
    assert enc == "utf-8-sig"
    assert text == "가나다"


def test_utf16_detected():
    raw = "법령".encode("utf-16")
    text, enc = detect_encoding(raw)
    assert enc == "utf-16"
    assert "법령" in text


def test_unknown_extension():
    doc = read_document("표.xlsx2", b"whatever")
    assert doc.error
    assert "지원하지 않는" in doc.error


def test_empty_file():
    doc = read_document("빈.txt", b"")
    assert doc.error == "빈 파일입니다."


def test_docx_paragraphs_and_tables():
    import docx

    document = docx.Document()
    document.add_paragraph("1. 「개인정보 보호법」 제29조")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "「전자정부법」"
    table.cell(0, 1).text = "제45조"
    table.cell(1, 0).text = "「지능정보화 기본법」"
    table.cell(1, 1).text = "제2조"
    buf = io.BytesIO()
    document.save(buf)

    doc = read_document("요청서.docx", buf.getvalue())
    assert doc.ok, doc.error
    assert "개인정보 보호법" in doc.text
    assert "전자정부법" in doc.text
    assert any("표" in n for n in doc.notes)


def test_docx_broken_file():
    doc = read_document("깨진.docx", b"not a real docx")
    assert doc.error


def test_html_strips_tags_and_scripts():
    raw = """<html><body><script>var x=1;</script>
    <p>「개인정보 보호법」</p><div>제29조</div></body></html>""".encode("utf-8")
    doc = read_document("공고.html", raw)
    assert doc.ok
    assert "개인정보 보호법" in doc.text
    assert "var x" not in doc.text


def test_csv_flattened():
    raw = "법령명,조문\n개인정보 보호법,제29조\n".encode("cp949")
    doc = read_document("목록.csv", raw)
    assert doc.ok
    assert "개인정보 보호법 | 제29조" in doc.text


def test_hwpx_extraction():
    section = """<?xml version="1.0" encoding="UTF-8"?>
    <hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"
            xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">
      <hp:p><hp:run><hp:t>「개인정보 보호법」 제29조</hp:t></hp:run></hp:p>
      <hp:p><hp:run><hp:t>제2조(정의)</hp:t></hp:run></hp:p>
    </hs:sec>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Contents/section0.xml", section)
        zf.writestr("mimetype", "application/hwp+zip")
    doc = read_document("요청서.hwpx", buf.getvalue())
    assert doc.ok, doc.error
    assert "개인정보 보호법" in doc.text
    assert "제2조(정의)" in doc.text


def test_hwp_wrong_signature():
    doc = read_document("가짜.hwp", b"not an ole file")
    assert doc.error
    assert "HWP" in doc.error or "인식" in doc.error


def test_pdf_without_text_reports_ocr_hint():
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    doc = read_document("스캔.pdf", buf.getvalue())
    assert doc.error
    assert "OCR" in doc.error
    assert doc.pages == 1


def test_merge_and_stats():
    a = read_document("a.txt", "「개인정보 보호법」".encode("utf-8"))
    b = read_document("b.txt", "「전자정부법」".encode("utf-8"))
    merged = merge_documents([a, b])
    assert "[파일: a.txt]" in merged and "[파일: b.txt]" in merged
    stats = document_stats([a, b])
    assert stats[0]["결과"] == "성공"


def test_merge_skips_failed_documents():
    ok = read_document("a.txt", "법".encode("utf-8"))
    bad = read_document("b.xlsx2", b"x")
    merged = merge_documents([ok, bad])
    assert "a.txt" in merged
    assert "b.xlsx2" not in merged


def test_clean_text_normalises():
    assert clean_text("가\x00나\r\n\r\n\r\n다  라") == "가나\n\n다 라"


def test_split_sentences():
    parts = split_sentences("첫 문장. 둘째 문장!\n셋째")
    assert len(parts) == 3


def test_looks_like_proposal():
    assert looks_like_proposal("제 안 요 청 서\n사업명: ...")
    assert looks_like_proposal("과 업 지 시 서")
    assert looks_like_proposal("협 약 서")
    assert looks_like_proposal("일반 문서") is None
