"""Shared stdlib HTTP client helpers with SSRF guards, DNS pinning, bounded reads, and retry/backoff."""

from __future__ import annotations

import email.utils
import http.client
import ipaddress
import logging
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

log = logging.getLogger(__name__)

MAX_REDIRECTS = 5
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class HttpFetchError(RuntimeError):
    """Structured error raised when an outbound HTTP request fails or is blocked."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def is_image_content_type(content_type: str) -> bool:
    """Return True if HTTP Content-Type is empty, an image/* MIME type, or application/octet-stream."""
    media_type = content_type.split(";", 1)[0].strip().lower()
    return not media_type or media_type.startswith("image/") or media_type == "application/octet-stream"


def _unwrap_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _assert_global_ip(raw_ip: str, original_url: str) -> str:
    ip = _unwrap_ip(ipaddress.ip_address(raw_ip))
    if not ip.is_global:
        raise ValueError(f"Blocked non-public destination IP {ip} for URL {original_url!r}")
    return str(ip)


def validate_public_http_url(url: str) -> tuple[urllib.parse.ParseResult, list[str]]:
    """Validate that `url` uses http/https and resolves strictly to globally routable public IPs.

    Returns `(parsed_url, resolved_public_ips)`.
    """
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme {parsed.scheme!r}; only http/https allowed")
    host = parsed.hostname
    if not host:
        raise ValueError(f"URL has no hostname: {url!r}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    is_ip_literal = False
    try:
        ipaddress.ip_address(host)
        is_ip_literal = True
    except ValueError:
        pass
    if is_ip_literal:
        return parsed, [_assert_global_ip(host, url)]

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Could not resolve hostname {host!r}: {exc}") from exc
    if not infos:
        raise ValueError(f"No IP addresses resolved for hostname {host!r}")

    resolved: list[str] = []
    for _family, _socktype, _proto, _canonname, sockaddr in infos:
        ip_str = _assert_global_ip(str(sockaddr[0]), url)
        if ip_str not in resolved:
            resolved.append(ip_str)
    return parsed, resolved


def make_host_allowlist_validator(
    *,
    exact_hosts: frozenset[str] = frozenset(),
    suffix_hosts: tuple[str, ...] = (),
    require_https: bool = True,
) -> Callable[[str], list[str] | None]:
    """Return a URL validator that pins requests strictly to an explicit scheme + host allowlist."""

    def _validate(url: str) -> list[str] | None:
        parsed = urllib.parse.urlparse(url)
        if require_https and parsed.scheme != "https":
            raise ValueError(f"Only https:// URLs are allowed (got {parsed.scheme!r})")
        if not require_https and parsed.scheme not in {"http", "https"}:
            raise ValueError(f"Unsupported URL scheme {parsed.scheme!r}")
        host = (parsed.hostname or "").lower()
        if not host:
            raise ValueError(f"URL has no hostname: {url!r}")
        allowed = host in exact_hosts or any(host == s or host.endswith("." + s) for s in suffix_hosts)
        if not allowed:
            raise ValueError(f"Blocked host outside allowlist: {host!r}")
        return None

    return _validate


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that connects directly to a pre-validated IP to prevent DNS rebinding TOCTOU."""

    def __init__(self, host: str, pinned_ip: str, **kwargs: Any) -> None:
        super().__init__(host, **kwargs)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        src_addr = getattr(self, "source_address", None)
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, src_addr)
        if getattr(self, "_tunnel_host", None):
            self._tunnel()  # type: ignore[attr-defined]


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection connecting to a pre-validated IP while preserving TLS SNI and hostname checks."""

    def __init__(self, host: str, pinned_ip: str, context: ssl.SSLContext, **kwargs: Any) -> None:
        super().__init__(host, context=context, **kwargs)
        self._pinned_ip = pinned_ip
        self._pinned_ctx = context

    def connect(self) -> None:
        src_addr = getattr(self, "source_address", None)
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, src_addr)
        tunnel_host = getattr(self, "_tunnel_host", None)
        server_hostname = tunnel_host if tunnel_host else self.host
        if tunnel_host:
            self.sock = raw_sock
            self._tunnel()  # type: ignore[attr-defined]
        self.sock = self._pinned_ctx.wrap_socket(raw_sock, server_hostname=server_hostname)


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, pinned_ips: dict[str, str]) -> None:
        super().__init__()
        self._pinned_ips = pinned_ips

    def http_open(self, req: urllib.request.Request) -> Any:
        host = (urllib.parse.urlparse(req.full_url).hostname or "").lower()
        pinned_ip = self._pinned_ips.get(host)
        if not pinned_ip:
            return super().http_open(req)
        return self.do_open(
            lambda h, **kw: _PinnedHTTPConnection(h, pinned_ip=pinned_ip, **kw),
            req,
        )


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, pinned_ips: dict[str, str], context: ssl.SSLContext | None = None) -> None:
        effective_ctx = context if context is not None else ssl.create_default_context()
        super().__init__(context=effective_ctx)
        self._pinned_ips = pinned_ips
        self._pinned_ctx = effective_ctx

    def https_open(self, req: urllib.request.Request) -> Any:
        host = (urllib.parse.urlparse(req.full_url).hostname or "").lower()
        pinned_ip = self._pinned_ips.get(host)
        if not pinned_ip:
            return super().https_open(req)
        ctx = self._pinned_ctx
        return self.do_open(
            lambda h, **kw: _PinnedHTTPSConnection(h, pinned_ip=pinned_ip, context=ctx, **kw),
            req,
        )


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every redirect hop against the supplied validator (and update pinned IPs)."""

    max_redirections = MAX_REDIRECTS

    def __init__(
        self,
        validator: Callable[[str], list[str] | None],
        pinned_ips: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._validator = validator
        self._pinned_ips = pinned_ips if pinned_ips is not None else {}

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        ips = self._validator(resolved)
        if ips:
            host = (urllib.parse.urlparse(resolved).hostname or "").lower()
            self._pinned_ips[host] = ips[0]
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def build_safe_opener(
    *,
    validator: Callable[[str], list[str] | None] | None = None,
    ssl_context: ssl.SSLContext | None = None,
    disable_proxies: bool = True,
    pin_public_ips: bool = False,
    extra_handlers: Sequence[Any] = (),
) -> tuple[urllib.request.OpenerDirector, dict[str, str]]:
    """Build a hardened urllib OpenerDirector with redirect validation, optional DNS pinning, and no env proxies."""
    pinned_ips: dict[str, str] = {}
    handlers: list[Any] = []
    if disable_proxies:
        handlers.append(urllib.request.ProxyHandler({}))
    if pin_public_ips:
        handlers.append(_PinnedHTTPHandler(pinned_ips))
        handlers.append(_PinnedHTTPSHandler(pinned_ips, context=ssl_context))
    elif ssl_context is not None:
        handlers.append(urllib.request.HTTPSHandler(context=ssl_context))
    if validator is not None:
        handlers.append(SafeRedirectHandler(validator, pinned_ips))
    handlers.extend(extra_handlers)
    return urllib.request.build_opener(*handlers), pinned_ips


def read_bounded(resp: Any, max_bytes: int, label: str = "response") -> bytes:
    """Read an HTTP response in 64 KiB chunks, refusing payloads larger than `max_bytes`."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"{label} exceeded safety limit of {max_bytes} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


def parse_retry_after(header_val: str | None, default_sec: float) -> float:
    """Parse HTTP `Retry-After` (seconds or HTTP-date), capped to a reasonable backoff."""
    if not header_val:
        return default_sec
    raw = header_val.strip()
    try:
        return min(max(float(raw), 0.1), 60.0)
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        delta = (dt - datetime.now(UTC)).total_seconds()
        return min(max(delta, 0.1), 60.0)
    except (TypeError, ValueError, OverflowError):
        return default_sec


def _sanitize_url_for_log(url: str) -> str:
    """Strip userinfo and sensitive query parameter values before logging a URL."""
    parsed = urllib.parse.urlparse(url)
    netloc = parsed.hostname or ""
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    if not parsed.query:
        return urllib.parse.urlunparse((parsed.scheme, netloc, parsed.path, "", "", ""))
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    redacted = [
        (k, "[REDACTED]" if any(s in k.lower() for s in ("key", "token", "secret", "pass", "auth")) else v)
        for k, v in pairs
    ]
    return urllib.parse.urlunparse((parsed.scheme, netloc, parsed.path, "", urllib.parse.urlencode(redacted), ""))


def http_request_bytes(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    max_bytes: int = 10 * 1024 * 1024,
    label: str = "response",
    retries: int = 3,
    backoff_base: float = 1.0,
    validator: Callable[[str], list[str] | None] | None = None,
    ssl_context: ssl.SSLContext | None = None,
    disable_proxies: bool = True,
    pin_public_ips: bool = False,
    opener: urllib.request.OpenerDirector | None = None,
    pinned_ips: dict[str, str] | None = None,
    expect_image: bool = False,
) -> tuple[bytes, int, str]:
    """Perform a hardened HTTP request with retry/backoff, bounded read, and INFO/WARNING logging.

    Returns `(body_bytes, status_code, content_type)`.
    """
    initial_ips = validator(url) if validator is not None else None
    if opener is None:
        opener, pinned_ips = build_safe_opener(
            validator=validator,
            ssl_context=ssl_context,
            disable_proxies=disable_proxies,
            pin_public_ips=pin_public_ips,
        )
    if initial_ips and pinned_ips is not None:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        pinned_ips[host] = initial_ips[0]

    safe_url = _sanitize_url_for_log(url)
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    attempts = max(1, retries)

    for attempt in range(attempts):
        log.info("HTTP %s %s (attempt %s/%s)", method, safe_url, attempt + 1, attempts)
        try:
            with opener.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200))
                ctype = str(resp.headers.get("Content-Type") or "")
                if expect_image and not is_image_content_type(ctype):
                    raise HttpFetchError(f"Expected image content-type from {safe_url}, got {ctype!r}", status=status)
                body = read_bounded(resp, max_bytes, label=label)
                log.info("HTTP %s %s (%s bytes, %s)", status, safe_url, len(body), ctype or "unknown")
                return body, status, ctype
        except urllib.error.HTTPError as exc:
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            log.warning("HTTP error %s for %s: %s", exc.code, safe_url, exc.reason)
            if exc.code in RETRYABLE_STATUS_CODES and attempt + 1 < attempts:
                time.sleep(parse_retry_after(retry_after, backoff_base * (attempt + 1)))
                continue
            raise HttpFetchError(f"HTTP {exc.code} for {safe_url}: {exc.reason}", status=exc.code) from exc
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            log.warning("Network error for %s: %s", safe_url, exc)
            if attempt + 1 < attempts:
                time.sleep(backoff_base * (attempt + 1))
                continue
            raise HttpFetchError(f"Network error for {safe_url}: {exc}") from exc

    raise AssertionError("unreachable")


def http_get_bytes(url: str, **kwargs: Any) -> tuple[bytes, int, str]:
    """Thin GET wrapper around `http_request_bytes`."""
    return http_request_bytes(url, method="GET", **kwargs)
