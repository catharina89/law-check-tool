# -*- coding: utf-8 -*-
"""
lawcheck — 제안요청서 법령·지침 최신화 점검 라이브러리
=====================================================
Streamlit UI(app.py)와 분리된 순수 로직 묶음.

    from lawcheck import LawApi, check_name, extract_citations

    api = LawApi(oc="발급받은 OC")
    check_name(api, "정보통신망법").label
"""
from .api import LawApi, SearchResult
from .config import APP_NAME, APP_VERSION, DISCLAIMER
from .extract import (
    article_to_jo_code, extract_annex_refs, extract_article_refs, extract_citations,
    extract_law_article_pairs, extract_law_names, format_article_label,
    normalize_name, parse_article_label, resolve_alias_or_rename,
)
from .httpclient import ApiError, HttpClient
from .textio import DocumentText, read_document
from .verify import (
    ArticleCheck, NameCheck, analyze_document, check_article, check_name, diff_versions,
    law_system, upcoming_changes, verify_articles, verify_names,
)

__all__ = [
    "APP_NAME", "APP_VERSION", "DISCLAIMER",
    "LawApi", "SearchResult", "ApiError", "HttpClient",
    "DocumentText", "read_document",
    "NameCheck", "ArticleCheck", "check_name", "check_article", "verify_names",
    "verify_articles", "analyze_document", "law_system", "upcoming_changes", "diff_versions",
    "extract_law_names", "extract_citations", "extract_law_article_pairs", "extract_article_refs",
    "extract_annex_refs", "parse_article_label", "format_article_label", "article_to_jo_code",
    "normalize_name", "resolve_alias_or_rename",
]
