# -*- coding: utf-8 -*-
"""
hwp_reader.py — 이전 버전 호환 계층 (deprecated)
==============================================
실제 구현은 `lawcheck/hwpreader.py`로 옮겼습니다.
`from hwp_reader import extract_text_auto` 형태의 기존 코드는 그대로 동작합니다.
"""
from lawcheck.hwpreader import (  # noqa: F401
    detect_hwp_kind, extract_text_auto, extract_text_from_hwp, extract_text_from_hwpx,
)

__all__ = ["extract_text_auto", "extract_text_from_hwp", "extract_text_from_hwpx", "detect_hwp_kind"]
