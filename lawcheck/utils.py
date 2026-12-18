# -*- coding: utf-8 -*-
"""
lawcheck.utils — 날짜·문자열 소도구
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    return datetime.now(KST)


def today_kst() -> date:
    return now_kst().date()


def format_date(raw, sep: str = ".") -> str:
    """'20260101' / '2026.01.01' / 20260101 → '2026.01.01'. 해석 불가면 원문 유지."""
    if raw is None:
        return ""
    s = str(raw).strip()
    digits = re.sub(r"\D", "", s)
    if len(digits) == 8:
        return f"{digits[:4]}{sep}{digits[4:6]}{sep}{digits[6:]}"
    return s


def parse_ymd(raw):
    """'20260101' 등을 date로. 실패하면 None."""
    if raw is None:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if len(digits) != 8:
        return None
    try:
        return datetime.strptime(digits, "%Y%m%d").date()
    except ValueError:
        return None


def safe_int(value, default: int = 0) -> int:
    try:
        m = re.search(r"-?\d+", str(value))
        return int(m.group()) if m else default
    except Exception:
        return default


def truncate(text: str, limit: int = 140, suffix: str = "…") -> str:
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + suffix


def d_day(target) -> int | None:
    """오늘 기준 남은 일수(미래면 양수)."""
    d = target if isinstance(target, date) else parse_ymd(target)
    if not d:
        return None
    return (d - today_kst()).days


def chunked(seq, size: int):
    for i in range(0, len(seq), size):
        yield seq[i:i + size]
