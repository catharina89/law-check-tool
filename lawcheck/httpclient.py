# -*- coding: utf-8 -*-
"""
lawcheck.httpclient — 국가법령정보센터 API 통신 계층
==================================================
- 재시도(404·429·5xx 포함)와 지수적 백오프
- 최소 호출 간격(rate limit)으로 차단 위험 감소
- 메모리 + 디스크 TTL 캐시로 같은 법령을 반복 조회하지 않음
- 빈 응답·HTML 오류 페이지·인증 실패를 구분해 사람이 읽을 수 있는 오류로 변환
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .config import (
    CACHE_TTL_SECONDS, DEFAULT_RETRIES, DEFAULT_TIMEOUT, DISK_CACHE_MAX_ENTRIES,
    DISK_CACHE_TTL_SECONDS, MIN_REQUEST_INTERVAL, RETRY_BACKOFF, RETRY_STATUS, USER_AGENT,
)

AUTH_FAILURE_MARKERS = ("사용자 정보 검증에 실패", "사용자 검증", "등록된 IP", "인증값")


class ApiError(Exception):
    """API 호출 실패. kind로 원인을 구분해 화면에 안내한다."""

    GUIDES = {
        "auth": "API 인증값(OC)이 없거나 이 서버의 IP·도메인이 법제처에 등록되지 않았습니다. "
                "open.law.go.kr에서 활용 신청 후 Streamlit Secrets의 LAW_API_OC 값을 확인해 주세요.",
        "network": "국가법령정보센터에 연결하지 못했습니다. 네트워크 상태이거나 방화벽에서 차단되었을 수 있습니다.",
        "timeout": "응답이 제한 시간 안에 오지 않았습니다. 잠시 후 다시 시도해 주세요.",
        "rate": "호출 한도를 초과했습니다(HTTP 429). 1~2분 뒤에 다시 시도하거나 한 번에 검사하는 건수를 줄여 주세요.",
        "server": "법제처 서버에 일시적 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
        "badresponse": "응답을 해석하지 못했습니다(빈 응답 또는 안내 페이지). 잠시 후 다시 시도해 주세요.",
        "notfound": "요청한 자료를 찾지 못했습니다.",
        "config": "API 설정이 필요합니다.",
    }

    def __init__(self, kind: str, message: str, status: int | None = None, detail: str = ""):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.detail = detail

    @property
    def user_message(self) -> str:
        guide = self.GUIDES.get(self.kind, "")
        head = f"[{self.kind}] {self}"
        return f"{head}\n{guide}" if guide else head

    @property
    def short(self) -> str:
        return f"{self} ({self.kind}{f', HTTP {self.status}' if self.status else ''})"


@dataclass
class Response:
    text: str
    url: str
    status: int = 200
    from_cache: bool = False
    elapsed_ms: int = 0


@dataclass
class Stats:
    requests: int = 0
    cache_hits: int = 0
    failures: int = 0
    by_kind: dict = field(default_factory=dict)

    def note_failure(self, kind: str) -> None:
        self.failures += 1
        self.by_kind[kind] = self.by_kind.get(kind, 0) + 1

    def as_dict(self) -> dict:
        return {"requests": self.requests, "cache_hits": self.cache_hits, "failures": self.failures}


class _TTLCache:
    def __init__(self, ttl: int):
        self.ttl = ttl
        self._data: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            hit = self._data.get(key)
        if not hit:
            return None
        ts, value = hit
        if time.time() - ts > self.ttl:
            with self._lock:
                self._data.pop(key, None)
            return None
        return value

    def set(self, key: str, value: str) -> None:
        with self._lock:
            self._data[key] = (time.time(), value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        return len(self._data)


class _DiskCache:
    """프로세스가 재시작돼도 같은 조회를 반복하지 않도록 임시 폴더에 보관한다."""

    def __init__(self, ttl: int = DISK_CACHE_TTL_SECONDS, max_entries: int = DISK_CACHE_MAX_ENTRIES,
                 directory: str | None = None):
        self.ttl = ttl
        self.max_entries = max_entries
        self.dir = directory or os.path.join(tempfile.gettempdir(), "lawcheck-cache")
        self._lock = threading.Lock()
        self.enabled = True
        try:
            os.makedirs(self.dir, exist_ok=True)
        except Exception:
            self.enabled = False

    def _path(self, key: str) -> str:
        return os.path.join(self.dir, hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")

    def get(self, key: str) -> str | None:
        if not self.enabled:
            return None
        try:
            with open(self._path(key), "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            if time.time() - payload.get("ts", 0) > self.ttl:
                return None
            return payload.get("text")
        except Exception:
            return None

    def set(self, key: str, value: str) -> None:
        if not self.enabled:
            return
        try:
            with self._lock:
                if len(os.listdir(self.dir)) > self.max_entries:
                    for name in sorted(os.listdir(self.dir))[: self.max_entries // 4]:
                        try:
                            os.remove(os.path.join(self.dir, name))
                        except Exception:
                            pass
            with open(self._path(key), "w", encoding="utf-8") as fh:
                json.dump({"ts": time.time(), "text": value}, fh, ensure_ascii=False)
        except Exception:
            pass

    def clear(self) -> None:
        if not self.enabled:
            return
        try:
            for name in os.listdir(self.dir):
                try:
                    os.remove(os.path.join(self.dir, name))
                except Exception:
                    pass
        except Exception:
            pass


def _decode_body(raw: bytes, content_type: str = "") -> str:
    if not raw:
        return ""
    # XML 선언의 encoding 속성을 우선 사용
    head = raw[:200].decode("ascii", errors="ignore")
    for enc in ("utf-8", "euc-kr", "cp949"):
        if f'encoding="{enc}"' in head.lower() or f"encoding='{enc}'" in head.lower():
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                break
    for enc in ("utf-8", "cp949", "euc-kr"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def is_html_document(text: str) -> bool:
    head = (text or "")[:400].lstrip().lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<head>" in head


def is_auth_failure(text: str) -> bool:
    t = text or ""
    return any(marker in t for marker in AUTH_FAILURE_MARKERS) and "실패" in t


class HttpClient:
    """법제처 DRF API 전용 HTTP 클라이언트(스레드 안전)."""

    def __init__(self, timeout: int = DEFAULT_TIMEOUT, retries: int = DEFAULT_RETRIES,
                 min_interval: float = MIN_REQUEST_INTERVAL, ttl: int = CACHE_TTL_SECONDS,
                 use_disk_cache: bool = True, rate_limit: bool = True):
        self.timeout = timeout
        self.retries = max(1, retries)
        self.min_interval = max(0.0, min_interval) if rate_limit else 0.0
        self.memory = _TTLCache(ttl)
        self.disk = _DiskCache() if use_disk_cache else None
        self.stats = Stats()
        self._rate_lock = threading.Lock()
        self._last_call = 0.0

    # -- 캐시 ------------------------------------------------------
    def clear_cache(self) -> None:
        self.memory.clear()
        if self.disk:
            self.disk.clear()

    def _cache_get(self, key: str) -> str | None:
        hit = self.memory.get(key)
        if hit is not None:
            self.stats.cache_hits += 1
            return hit
        if self.disk:
            hit = self.disk.get(key)
            if hit is not None:
                self.memory.set(key, hit)
                self.stats.cache_hits += 1
                return hit
        return None

    def _cache_set(self, key: str, value: str) -> None:
        self.memory.set(key, value)
        if self.disk:
            self.disk.set(key, value)

    # -- 호출 ------------------------------------------------------
    def _throttle(self) -> None:
        if not self.min_interval:
            return
        with self._rate_lock:
            wait = self.min_interval - (time.time() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.time()

    def get(self, base_url: str, params: dict, *, allow_html: bool = False,
            use_cache: bool = True, retries: int | None = None, timeout: int | None = None) -> Response:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        url = f"{base_url}?{urllib.parse.urlencode(clean, encoding='utf-8')}"

        if use_cache:
            cached = self._cache_get(url)
            if cached is not None:
                return Response(text=cached, url=url, from_cache=True)

        attempts = retries or self.retries
        started = time.time()
        last_error: ApiError | None = None

        for attempt in range(1, attempts + 1):
            self._throttle()
            self.stats.requests += 1
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/xml,text/xml,application/json,*/*",
                })
                with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                    raw = resp.read()
                    status = getattr(resp, "status", 200)
                    ctype = resp.headers.get("Content-Type", "") if resp.headers else ""
                text = _decode_body(raw, ctype)

                if is_auth_failure(text):
                    err = ApiError("auth", "국가법령정보센터가 API 인증값을 거부했습니다.", status=status,
                                   detail=text[:300])
                    self.stats.note_failure("auth")
                    raise err
                if not text.strip():
                    raise ApiError("badresponse", "빈 응답을 받았습니다.", status=status)
                if is_html_document(text) and not allow_html:
                    raise ApiError("badresponse", "API가 HTML 안내 페이지를 반환했습니다.", status=status,
                                   detail=text[:200])

                elapsed = int((time.time() - started) * 1000)
                if use_cache:
                    self._cache_set(url, text)
                return Response(text=text, url=url, status=status, elapsed_ms=elapsed)

            except ApiError as e:
                last_error = e
                if e.kind == "auth":      # 인증 오류는 재시도해도 같다
                    raise
                if e.kind == "badresponse" and attempt < attempts:
                    time.sleep(RETRY_BACKOFF * attempt)
                    continue
                if attempt >= attempts:
                    self.stats.note_failure(e.kind)
                    raise
            except urllib.error.HTTPError as e:
                status = e.code
                if status in RETRY_STATUS and attempt < attempts:
                    time.sleep(RETRY_BACKOFF * attempt)
                    continue
                kind = "rate" if status == 429 else ("server" if status >= 500 else "network")
                self.stats.note_failure(kind)
                raise ApiError(kind, f"HTTP {status} 오류가 발생했습니다.", status=status) from e
            except (socket.timeout, TimeoutError):
                if attempt < attempts:
                    time.sleep(RETRY_BACKOFF * attempt)
                    continue
                self.stats.note_failure("timeout")
                raise ApiError("timeout", "응답 대기 시간을 초과했습니다.") from None
            except urllib.error.URLError as e:
                reason = getattr(e, "reason", e)
                if attempt < attempts:
                    time.sleep(RETRY_BACKOFF * attempt)
                    continue
                self.stats.note_failure("network")
                raise ApiError("network", f"연결 오류: {reason}") from e
            except Exception as e:  # pragma: no cover - 예상치 못한 오류
                self.stats.note_failure("network")
                raise ApiError("network", f"요청 처리 중 오류: {e}") from e

        self.stats.note_failure("badresponse")
        raise last_error or ApiError("badresponse", "요청을 완료하지 못했습니다.")
