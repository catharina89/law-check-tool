# -*- coding: utf-8 -*-
"""
lawcheck.hwpreader — HWP / HWPX 텍스트 추출
==========================================
외부 전용 라이브러리 없이 표준 라이브러리만으로 동작한다.

- HWP 5.x : OLE2(CFB) + raw deflate. olefile로 스트림 접근, 레코드 구조 파싱
            (본문이 비어 있는 배포용·보안 문서는 PrvText 미리보기 본문으로 대체)
- HWPX    : ZIP + XML(OWPML). zipfile + ElementTree로 처리. 표·글상자 안의
            문단도 함께 수집한다.
"""
from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET

# HWP 레코드 태그 (HWP 5.0 스펙)
HWPTAG_BEGIN = 0x10
HWPTAG_PARA_TEXT = HWPTAG_BEGIN + 51   # 67: 문단의 실제 텍스트

# 본문에 섞여 있는 제어문자 중 문단/탭 구분으로 취급할 것
INLINE_CTRL_EXTENDED = {1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23}
PARA_BREAK_CTRL = {10, 13}
TAB_CTRL = {9}

OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _decompress(data: bytes) -> bytes:
    """HWP 스트림 압축 해제: raw deflate → zlib 순으로 시도."""
    if not data:
        return b""
    try:
        return zlib.decompress(data, -15)
    except zlib.error:
        pass
    try:
        return zlib.decompress(data)
    except zlib.error:
        pass
    return data  # 비압축 문서


def _parse_para_text(payload: bytes) -> str:
    """HWPTAG_PARA_TEXT 레코드 payload에서 순수 텍스트를 뽑는다."""
    out = []
    i, n = 0, len(payload)
    while i + 1 < n:
        code = struct.unpack_from("<H", payload, i)[0]
        if code in PARA_BREAK_CTRL:
            out.append("\n")
            i += 2
        elif code in TAB_CTRL:
            out.append("\t")
            i += 2
        elif code in INLINE_CTRL_EXTENDED:
            # 확장 컨트롤: 본체 2바이트 + 추가 12워드 + 종료 2바이트 = 32바이트
            i += 32
        elif code < 32:
            i += 2
        else:
            out.append(chr(code))
            i += 2
    return "".join(out)


def _iter_records(buf: bytes):
    """HWP 레코드 스트림을 순회한다(헤더 4~8바이트 + payload)."""
    i, n = 0, len(buf)
    while i + 4 <= n:
        header = struct.unpack_from("<I", buf, i)[0]
        tag_id = header & 0x3FF
        size = (header >> 20) & 0xFFF
        i += 4
        if size == 0xFFF:
            if i + 4 > n:
                break
            size = struct.unpack_from("<I", buf, i)[0]
            i += 4
        if i + size > n:
            break
        yield tag_id, buf[i:i + size]
        i += size


def _preview_text(ole) -> str:
    """배포용·보안 문서에서도 남아 있는 PrvText(미리보기) 본문을 읽는다."""
    try:
        if ole.exists("PrvText"):
            raw = ole.openstream("PrvText").read()
            text = raw.decode("utf-16-le", errors="ignore")
            return text.replace("\r", "\n").strip()
    except Exception:
        return ""
    return ""


def extract_text_from_hwp(file_bytes: bytes):
    """HWP 5.x (OLE2) 바이트에서 텍스트를 추출한다. 반환: (text, error)"""
    try:
        import olefile
    except ImportError:  # pragma: no cover - 설치 안내용
        return None, "olefile 라이브러리를 불러오지 못했습니다. requirements.txt를 확인해 주세요."

    if not file_bytes[:8].startswith(OLE_SIGNATURE[:4]):
        return None, "올바른 HWP 5.x 파일이 아닙니다(OLE 구조가 아님)."

    try:
        ole = olefile.OleFileIO(io.BytesIO(file_bytes))
    except Exception as e:
        return None, f"HWP 파일을 열지 못했습니다: {e}"

    try:
        is_compressed, is_encrypted = True, False
        if ole.exists("FileHeader"):
            fh = ole.openstream("FileHeader").read()
            if len(fh) >= 40:
                flags = struct.unpack_from("<I", fh, 36)[0]
                is_compressed = bool(flags & 0x01)
                is_encrypted = bool(flags & 0x02)

        sections = []
        for entry in ole.listdir():
            if len(entry) >= 2 and entry[0] in ("BodyText", "ViewText"):
                m = re.match(r"Section(\d+)$", entry[1])
                if m:
                    sections.append((int(m.group(1)), entry))
        sections.sort(key=lambda x: x[0])

        all_text = []
        if sections:
            for _, entry in sections:
                try:
                    raw = ole.openstream(entry).read()
                except Exception:
                    continue
                buf = _decompress(raw) if is_compressed else raw
                paras = [
                    _parse_para_text(payload)
                    for tag_id, payload in _iter_records(buf)
                    if tag_id == HWPTAG_PARA_TEXT
                ]
                all_text.append("\n".join(paras))

        text = "\n".join(t for t in all_text if t)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()

        if not text:
            preview = _preview_text(ole)
            if preview:
                return preview, None
            if is_encrypted:
                return None, "암호가 설정된 HWP 파일입니다. 암호를 해제한 뒤 다시 올려 주세요."
            return None, (
                "본문(BodyText)에서 텍스트를 추출하지 못했습니다. "
                "배포용 문서이거나 문서보안(DRM)이 적용된 파일일 수 있습니다."
            )
        return text, None
    except Exception as e:
        return None, f"HWP 파일 처리 중 오류: {e}"
    finally:
        try:
            ole.close()
        except Exception:
            pass


def _localname(tag: str) -> str:
    return tag.split("}")[-1].lower()


def extract_text_from_hwpx(file_bytes: bytes):
    """HWPX(ZIP + OWPML XML) 바이트에서 텍스트를 추출한다. 반환: (text, error)"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(file_bytes))
    except zipfile.BadZipFile:
        return None, "올바른 HWPX 파일이 아닙니다(ZIP 구조가 아님)."

    try:
        names = zf.namelist()
        section_files = []
        for nm in names:
            m = re.search(r"section(\d+)\.xml$", nm, re.IGNORECASE)
            if m:
                section_files.append((int(m.group(1)), nm))
        section_files.sort(key=lambda x: x[0])
        if not section_files:
            section_files = [
                (i, nm) for i, nm in enumerate(names)
                if nm.lower().endswith(".xml") and "content" in nm.lower()
            ]
        if not section_files:
            return None, "문서 본문(section xml)을 찾지 못했습니다."

        lines: list[str] = []
        for _, nm in section_files:
            try:
                root = ET.fromstring(zf.read(nm))
            except Exception:
                continue
            for elem in root.iter():
                if _localname(elem.tag) != "p":
                    continue
                parts: list[str] = []
                for sub in elem.iter():
                    if _localname(sub.tag) in ("t", "tab", "br") and sub.text:
                        parts.append(sub.text)
                    elif _localname(sub.tag) == "tab":
                        parts.append("\t")
                line = "".join(parts).strip()
                if line:
                    lines.append(line)

        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        if not text:
            return None, "HWPX 파일에서 텍스트를 추출하지 못했습니다."
        return text, None
    except Exception as e:
        return None, f"HWPX 파일 처리 중 오류: {e}"
    finally:
        try:
            zf.close()
        except Exception:
            pass


def detect_hwp_kind(file_bytes: bytes, filename: str = "") -> str:
    """'hwp' | 'hwpx' | '' — 시그니처 우선, 확장자는 보조."""
    head = file_bytes[:8]
    if head.startswith(b"PK\x03\x04"):
        return "hwpx"
    if head.startswith(OLE_SIGNATURE[:4]):
        return "hwp"
    name = (filename or "").lower()
    if name.endswith(".hwpx"):
        return "hwpx"
    if name.endswith(".hwp"):
        return "hwp"
    return ""


def extract_text_auto(file_bytes: bytes, filename: str = ""):
    """확장자/시그니처로 형식을 판별해 적절한 추출기를 호출한다."""
    kind = detect_hwp_kind(file_bytes, filename)
    if kind == "hwpx":
        return extract_text_from_hwpx(file_bytes)
    if kind == "hwp":
        return extract_text_from_hwp(file_bytes)
    return None, "HWP/HWPX 형식으로 인식되지 않는 파일입니다."
