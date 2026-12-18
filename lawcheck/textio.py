# -*- coding: utf-8 -*-
"""
lawcheck.textio — 문서 텍스트 추출·정규화
=========================================
지원 형식: txt / md / csv / htm(l) / xml / docx / pdf / hwp / hwpx
외부 API 없이 로컬에서만 동작하며, 실패하면 (None, 사람이 읽을 수 있는 오류)를 돌려준다.
"""
from __future__ import annotations

import csv
import html as html_lib
import io
import re
from dataclasses import dataclass, field

from . import hwpreader

TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "cp949", "euc-kr", "utf-16", "latin-1")

SUPPORTED_EXTENSIONS = ("txt", "md", "csv", "htm", "html", "xml", "docx", "pdf", "hwp", "hwpx")


@dataclass
class DocumentText:
    """문서 한 건의 추출 결과."""
    name: str
    text: str = ""
    kind: str = ""
    encoding: str = ""
    pages: int = 0
    error: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.text) and not self.error

    @property
    def chars(self) -> int:
        return len(self.text or "")


# ------------------------------------------------------------------
# 공통 정리
# ------------------------------------------------------------------
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(text: str) -> str:
    """제어문자 제거, 공백·줄바꿈 정리."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CTRL_RE.sub("", text)
    text = re.sub(r"[ \t\u00a0\u3000]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_sentences(text: str) -> list[str]:
    """문장 단위로 나눈다(마침표·줄바꿈·가운뎃점 목록 기준)."""
    if not text:
        return []
    parts = re.split(r"(?<=[.!?。])\s+|\n+", text)
    return [p.strip() for p in parts if p and p.strip()]


def detect_encoding(raw: bytes) -> tuple[str, str]:
    """(decoded_text, encoding) — BOM 우선, 이후 후보 인코딩 순차 시도."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace"), "utf-16"
    for enc in TEXT_ENCODINGS:
        try:
            return raw.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8(대체)"


# ------------------------------------------------------------------
# 형식별 추출기
# ------------------------------------------------------------------
def extract_plain(raw: bytes) -> tuple[str | None, str | None, str, list[str]]:
    text, enc = detect_encoding(raw)
    return clean_text(text), None, enc, []


def extract_csv_text(raw: bytes) -> tuple[str | None, str | None, str, list[str]]:
    text, enc = detect_encoding(raw)
    try:
        rows = list(csv.reader(io.StringIO(text)))
        flat = "\n".join(" | ".join(cell.strip() for cell in row) for row in rows if any(row))
        return clean_text(flat), None, enc, ["CSV 표를 텍스트로 펼쳤습니다."]
    except Exception as e:
        return clean_text(text), None, enc, [f"CSV 해석 실패, 원문 텍스트로 대체: {e}"]


_TAG_RE = re.compile(r"<[^>]+>")


def extract_html_text(raw: bytes) -> tuple[str | None, str | None, str, list[str]]:
    text, enc = detect_encoding(raw)
    body = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    body = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", body)
    body = _TAG_RE.sub(" ", body)
    body = html_lib.unescape(body)
    return clean_text(body), None, enc, []


def extract_docx_text(raw: bytes) -> tuple[str | None, str | None, str, list[str]]:
    notes: list[str] = []
    try:
        import docx  # python-docx
    except ImportError:  # pragma: no cover
        return None, "python-docx 라이브러리가 없습니다. requirements.txt를 확인해 주세요.", "", notes

    try:
        doc = docx.Document(io.BytesIO(raw))
    except Exception as e:
        return None, f"DOCX 파일을 열지 못했습니다: {e}", "", notes

    parts: list[str] = [p.text for p in doc.paragraphs if p.text and p.text.strip()]

    table_count = 0
    for table in doc.tables:
        table_count += 1
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    if table_count:
        notes.append(f"표 {table_count}개를 본문에 포함했습니다.")

    # 머리말·꼬리말
    for section in doc.sections:
        for holder, label in ((section.header, "머리말"), (section.footer, "꼬리말")):
            try:
                block = " ".join(p.text for p in holder.paragraphs if p.text)
                if block.strip():
                    parts.append(f"[{label}] {block.strip()}")
            except Exception:
                continue

    # 글상자(텍스트 상자) 안의 문구 — python-docx가 읽지 못하는 영역
    try:
        from docx.oxml.ns import qn  # noqa: F401
        body = doc.element.body
        box_texts = []
        for node in body.iter():
            tag = node.tag.split("}")[-1]
            if tag == "txbxContent":
                runs = [t.text for t in node.iter() if t.tag.split("}")[-1] == "t" and t.text]
                if runs:
                    box_texts.append("".join(runs).strip())
        known = set(parts)
        for bt in box_texts:
            if bt and bt not in known:
                parts.append(bt)
        if box_texts:
            notes.append(f"글상자 문구 {len(box_texts)}건을 추가로 읽었습니다.")
    except Exception:
        pass

    text = clean_text("\n".join(parts))
    if not text:
        return None, "DOCX에서 텍스트를 찾지 못했습니다.", "", notes
    return text, None, "", notes


def extract_pdf_text(raw: bytes) -> tuple[str | None, str | None, str, list[str], int]:
    notes: list[str] = []
    pages = 0
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover
        return None, "pypdf 라이브러리가 없습니다. requirements.txt를 확인해 주세요.", "", notes, 0

    try:
        reader = PdfReader(io.BytesIO(raw))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception:
                return None, "암호가 설정된 PDF입니다. 암호를 해제한 뒤 다시 올려 주세요.", "", notes, 0
        pages = len(reader.pages)
        chunks = []
        empty_pages = 0
        for page in reader.pages:
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
            if not t.strip():
                empty_pages += 1
            chunks.append(t)
        text = clean_text("\n".join(chunks))
        if not text:
            return None, (
                "PDF에서 텍스트를 추출하지 못했습니다. 이미지로 스캔한 PDF는 OCR이 필요합니다. "
                "한글(hwp/hwpx)·워드(docx) 원본을 올리시거나 본문을 붙여넣어 주세요."
            ), "", notes, pages
        if empty_pages:
            notes.append(f"텍스트가 없는 페이지 {empty_pages}/{pages}쪽(스캔 이미지일 수 있음).")
        if pages and len(text) / max(pages, 1) < 120:
            notes.append("쪽당 글자 수가 적어 일부 내용이 누락되었을 수 있습니다.")
        return text, None, "", notes, pages
    except Exception as e:
        return None, f"PDF 파일을 읽지 못했습니다: {e}", "", notes, pages


def read_document(name: str, raw: bytes) -> DocumentText:
    """파일명과 바이트로 텍스트를 추출한다. 시그니처를 우선 판별한다."""
    lower = (name or "").lower()
    ext = lower.rsplit(".", 1)[-1] if "." in lower else ""
    doc = DocumentText(name=name or "이름 없는 파일", kind=ext.upper())

    sized = len(raw or b"")
    if sized == 0:
        doc.error = "빈 파일입니다."
        return doc

    # 시그니처 기반 판별(확장자를 잘못 올린 경우 대비)
    if raw[:5] == b"%PDF-":
        ext = "pdf"
        doc.kind = "PDF"
    elif raw[:2] == b"PK" and ext in ("", "hwpx"):
        ext = "hwpx"
        doc.kind = "HWPX"
    elif raw[:4] == b"\xd0\xcf\x11\xe0" and ext in ("", "hwp", "hwpx"):
        ext = "hwp"
        doc.kind = "HWP"

    if ext == "pdf":
        text, err, enc, notes, pages = extract_pdf_text(raw)
        doc.text, doc.error, doc.encoding, doc.pages = text or "", err, enc, pages
        doc.notes.extend(notes)
    elif ext == "docx":
        text, err, enc, notes = extract_docx_text(raw)
        doc.text, doc.error, doc.encoding = text or "", err, enc
        doc.notes.extend(notes)
    elif ext in ("hwp", "hwpx"):
        text, err = hwpreader.extract_text_auto(raw, name)
        doc.text, doc.error = text or "", err
        if err:
            doc.error = (
                f"{err}\n\n"
                "문서보안(DRM)이 적용된 파일이거나 형식이 특이한 경우일 수 있습니다. "
                "한글에서 '다른 이름으로 저장'으로 hwpx 또는 docx로 저장해 다시 올려 보시거나, "
                "'본문을 붙여넣어 검사하기'를 이용해 주세요."
            )
    elif ext in ("htm", "html"):
        doc.text, doc.error, doc.encoding, notes = extract_html_text(raw)
        doc.notes.extend(notes)
    elif ext == "csv":
        doc.text, doc.error, doc.encoding, notes = extract_csv_text(raw)
        doc.notes.extend(notes)
    elif ext in ("txt", "md", "xml", "json", ""):
        doc.text, doc.error, doc.encoding, notes = extract_plain(raw)
        doc.notes.extend(notes)
        if ext == "":
            doc.kind = "텍스트"
    else:
        doc.error = (
            f"지원하지 않는 형식입니다(.{ext}). "
            "지원 형식: " + ", ".join(SUPPORTED_EXTENSIONS)
        )

    if doc.text:
        doc.text = clean_text(doc.text)
    return doc


def merge_documents(docs: list[DocumentText]) -> str:
    """여러 파일의 본문을 파일 경계 표지와 함께 하나로 합친다."""
    blocks = []
    for d in docs:
        if d.ok:
            blocks.append(f"[파일: {d.name}]\n{d.text}")
    return "\n\n".join(blocks)


def document_stats(docs: list[DocumentText]) -> list[dict]:
    """화면·리포트용 추출 결과 요약."""
    rows = []
    for d in docs:
        rows.append({
            "파일": d.name,
            "형식": d.kind,
            "글자 수": d.chars,
            "쪽 수": d.pages or "",
            "인코딩": d.encoding or "",
            "결과": "성공" if d.ok else "실패",
            "비고": " / ".join(d.notes + ([d.error.splitlines()[0]] if d.error else [])),
        })
    return rows


def looks_like_proposal(text: str) -> str | None:
    """문서 성격을 가볍게 추정해 화면 안내에 쓴다."""
    if not text:
        return None
    head = text[:4000]
    if re.search(r"제\s*안\s*요\s*청\s*서|과\s*업\s*지\s*시\s*서|입\s*찰\s*공\s*고", head):
        return "제안요청서·과업지시서로 보입니다"
    if re.search(r"협\s*약\s*서|계\s*약\s*서", head):
        return "계약서·협약서로 보입니다"
    if re.search(r"내\s*부\s*규\s*정|규\s*정\s*집|지\s*침", head):
        return "내부 규정·지침으로 보입니다"
    return None
