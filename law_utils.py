# -*- coding: utf-8 -*-
"""
law_utils.py — 이전 버전 호환 계층 (deprecated)
=============================================
v3.0부터 실제 로직은 `lawcheck/` 패키지로 옮겼습니다.
이 파일은 예전 코드·테스트·외부 스크립트가 같은 이름으로 계속 동작하도록
이름만 이어 주는 역할만 합니다. 새 코드는 `from lawcheck import ...`를 쓰세요.
"""
from __future__ import annotations

import pandas as pd

from lawcheck.config import KNOWN_ABOLISHED, KNOWN_RENAMES, LAW_ALIASES, STATUS_STYLE
from lawcheck.extract import (
    extract_article_refs, extract_law_article_pairs, extract_law_names,
    mention_info, normalize_name, resolve_alias_or_rename,
)
from lawcheck.report import to_excel
from lawcheck.utils import format_date, parse_ymd, today_kst

__all__ = [
    "bucket_of", "build_summary_df", "classify", "classify_article", "csv_safe",
    "excel_bytes_multi", "extract_article_refs", "extract_law_article_pairs",
    "extract_law_names", "format_date", "mention_info", "normalize_name",
    "pick_upcoming", "resolve_alias_or_rename", "row_style", "today_kst",
    "LAW_ALIASES", "KNOWN_RENAMES", "KNOWN_ABOLISHED", "STATUS_STYLE",
]


def bucket_of(status_label) -> str:
    from lawcheck.report import _bucket_of_label
    return _bucket_of_label(str(status_label))


def row_style(status_label: str) -> str:
    bg, fg = STATUS_STYLE.get(bucket_of(status_label), STATUS_STYLE["notfound"])
    return f"background-color: {bg}; color: {fg}"


def classify(name, result):
    """이전 시그니처 유지: (라벨, 버킷, 안내문)."""
    from lawcheck.verify import NameCheck, _classify_found
    nc = NameCheck(input_name=name)
    nc.official_name = (result or {}).get("name") or ""
    nc.change_type = (result or {}).get("change_type") or ""
    nc.hint = (result or {}).get("hint")
    nc.corrected_from = (result or {}).get("auto_corrected_from", "")
    nc.corrected_to = (result or {}).get("auto_corrected_to", "")
    nc.matched_by_abbr = bool((result or {}).get("matched_by_abbr"))
    if (result or {}).get("error") == "검색결과 없음":
        note = "현재 검색 결과가 없습니다. 폐지로 단정하지 말고 명칭·구분·연혁을 공식 사이트에서 확인하세요."
        return "⚠️ 검색결과 없음", "notfound", note
    if (result or {}).get("error"):
        return "⚠️ 확인필요", "error", "API 또는 응답 처리 오류입니다. 검색 실패만으로 폐지 여부를 판단할 수 없습니다."
    _classify_found(nc, name)
    return nc.label, nc.status, nc.note


def classify_article(result):
    """이전 시그니처 유지: (라벨, 안내문)."""
    from lawcheck.verify import classify_article as _ca
    result = result or {}
    if result.get("error"):
        return "⚠️ 확인필요", result["error"]
    if "content" in result and "no" not in result:
        article = {"content": result.get("content") or "", "changed": result.get("changed") or "",
                   "hang": [], "deleted": False}
        _status, label, note, _ = _ca(article, None)
        return label, note
    _status, label, note, _ = _ca(result, None)
    return label, note


def pick_upcoming(candidates, official_name, today=None):
    today = today or today_kst()
    want = normalize_name(official_name)
    dates = []
    for cand in candidates or []:
        if normalize_name(cand.get("name")) != want:
            continue
        d = parse_ymd(cand.get("enforce_date"))
        if d and d > today:
            dates.append(d)
    return min(dates) if dates else None


def excel_bytes_multi(sheets) -> bytes:
    return to_excel(sheets)


def csv_safe(df: pd.DataFrame) -> pd.DataFrame:
    def fix(v):
        if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + v
        return v
    return df.apply(lambda col: col.map(fix))


def build_summary_df(results_df, generated_at, source_label="", article_df=None):
    rows = [("생성 일시", generated_at.strftime("%Y-%m-%d %H:%M")),
            ("검사 대상", source_label or "-"),
            ("검사 건수", len(results_df))]
    if "검사 결과" in getattr(results_df, "columns", []):
        for label, n in results_df["검사 결과"].value_counts().to_dict().items():
            rows.append((f"  {label}", f"{n}건"))
    if article_df is not None and len(article_df) and "조문 검증 결과" in article_df:
        rows.append(("인용 조문 검증 건수", len(article_df)))
        for label, n in article_df["조문 검증 결과"].value_counts().to_dict().items():
            rows.append((f"  {label}", f"{n}건"))
    rows.append(("유의사항",
                 "참고용 자동 점검 결과입니다. 검색 실패·명칭 불일치만으로 폐지 여부를 단정하지 마시고, "
                 "시행일·개정 연혁·조문 적용 여부는 국가법령정보센터 공식 원문에서 최종 확인하세요."))
    return pd.DataFrame(rows, columns=["항목", "내용"])
