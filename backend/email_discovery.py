"""Careful extraction of explicitly published business emails from own websites."""
from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from html import unescape
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests
from requests.adapters import HTTPAdapter
from urllib3 import HTTPConnectionPool, HTTPSConnectionPool
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from database import utcnow
from models import EmailDiscoveryCache, WebsiteDomainRateLimit


logger = logging.getLogger(__name__)
_DOMAIN_LOCK = threading.Lock()
_ROBOTS_CACHE: dict[str, tuple[float, RobotFileParser]] = {}
_MAX_BODY_BYTES = 2_000_000
_MAX_REDIRECTS = 3
_DEFAULT_AGENT = "BusinessAutomationLabsCRMEmailDiscovery/0.1"
_EMAIL_RE = re.compile(
    r"(?<![A-Z0-9.!#$%&'*+/=?^_{|}~-])[A-Z0-9.!#$%&'*+/=?^_{|}~-]{1,64}"
    r"@[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?"
    r"(?:\.[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+",
    re.IGNORECASE,
)
_EMAIL_TYPE_LABELS = (
    ("sales", ("sales", "business enquiries", "business inquiries")),
    ("support", ("support", "help desk", "customer service")),
    ("billing", ("billing", "accounts payable", "invoicing")),
    ("booking", ("booking", "bookings", "reservation", "reservations")),
    ("careers", ("career", "careers", "recruitment", "jobs")),
    ("press", ("press", "media enquiries", "media inquiries")),
    ("general", ("general enquiries", "general inquiries", "contact", "email us")),
)


class EmailDiscoveryError(RuntimeError):
    """A website could not be inspected safely or reliably."""


@dataclass(frozen=True)
class EmailSiteResult:
    status: str
    emails: list[dict[str, str | None]]
    pages_checked: int
    website_accessed: bool
    was_cached: bool = False
    error_reason: str | None = None


def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return min(maximum, max(minimum, value))


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return min(maximum, max(minimum, value))


def _agent() -> str:
    configured = os.getenv("EMAIL_DISCOVERY_USER_AGENT", "").strip()
    return configured[:200] if configured else _DEFAULT_AGENT


def _canonical_website(value: str) -> tuple[str, str]:
    raw = (value or "").strip()
    if not raw:
        raise EmailDiscoveryError("No website is recorded for this business.")
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlsplit(raw)
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
        raise EmailDiscoveryError("Website URL must use HTTP or HTTPS.")
    if parsed.username is not None or parsed.password is not None:
        raise EmailDiscoveryError("Websites containing embedded credentials are skipped.")
    try:
        hostname = parsed.hostname.rstrip(".").encode("idna").decode("ascii").casefold()
        port = parsed.port
    except (UnicodeError, ValueError) as exc:
        raise EmailDiscoveryError("Website URL has an invalid host or port.") from exc
    if not hostname or hostname in {"localhost"} or hostname.endswith((".localhost", ".local", ".internal", ".lan")):
        raise EmailDiscoveryError("Local and internal website addresses are skipped.")
    netloc = hostname if port is None else f"{hostname}:{port}"
    path = parsed.path or "/"
    # Drop query strings and fragments so tracking parameters are not stored or fetched.
    canonical = urlunsplit((parsed.scheme.casefold(), netloc, path, "", ""))
    key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return canonical, key


def _resolve_public_addresses(hostname: str, port: int) -> tuple[str, ...]:
    """Resolve once, reject any non-public answer, and return the only IPs clients may connect to."""
    canonical_host = hostname.rstrip(".").encode("idna").decode("ascii").casefold()
    try:
        literal = ipaddress.ip_address(canonical_host)
    except ValueError:
        literal = None
    if literal is not None:
        if not literal.is_global:
            raise EmailDiscoveryError("Website host resolves to a non-public address; request skipped.")
        return (str(literal),)

    try:
        records = socket.getaddrinfo(canonical_host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise EmailDiscoveryError("Website host could not be resolved; request skipped.") from exc
    addresses: list[str] = []
    for record in records:
        try:
            address = ipaddress.ip_address(record[4][0].split("%", 1)[0])
        except (IndexError, ValueError) as exc:
            raise EmailDiscoveryError("Website host could not be validated; request skipped.") from exc
        if not address.is_global:
            raise EmailDiscoveryError("Website host resolves to a non-public address; request skipped.")
        normalized = str(address)
        if normalized not in addresses:
            addresses.append(normalized)
    if not addresses:
        raise EmailDiscoveryError("Website host could not be resolved; request skipped.")
    return tuple(addresses)


def _assert_public_host(hostname: str) -> None:
    """Compatibility helper for callers that only need to check a host."""
    _resolve_public_addresses(hostname, 443)


class _PinnedAddressAdapter(HTTPAdapter):
    """Connect to a validated IP while keeping the original HTTP Host and TLS identity."""

    def __init__(self) -> None:
        super().__init__(max_retries=0, pool_connections=8, pool_maxsize=1, pool_block=True)
        self._pools: dict[tuple[str, str, str, int], HTTPConnectionPool] = {}
        self._pools_lock = threading.Lock()

    def get_connection_with_tls_context(self, request, verify, proxies=None, cert=None):
        # Requests 2.32+ calls this hook; older supported versions call get_connection.
        return self.get_connection(request.url, proxies=proxies)

    def get_connection(self, url: str, proxies=None):
        if proxies:
            raise EmailDiscoveryError("Outbound proxies are disabled for public website lookup.")
        parsed = urlsplit(url)
        scheme = parsed.scheme.casefold()
        hostname = parsed.hostname or ""
        if scheme not in {"http", "https"} or not hostname:
            raise EmailDiscoveryError("Website URL must use HTTP or HTTPS.")
        try:
            port = parsed.port or (443 if scheme == "https" else 80)
            addresses = _resolve_public_addresses(hostname, port)
        except UnicodeError as exc:
            raise EmailDiscoveryError("Website URL has an invalid host.") from exc
        except ValueError as exc:
            raise EmailDiscoveryError("Website URL has an invalid port.") from exc

        # Pin this request to one of the addresses validated in the same DNS lookup.
        address = addresses[0]
        key = (scheme, hostname.casefold().rstrip("."), address, port)
        with self._pools_lock:
            pool = self._pools.get(key)
            if pool is None:
                if scheme == "https":
                    pool = HTTPSConnectionPool(
                        host=address,
                        port=port,
                        maxsize=1,
                        block=True,
                        cert_reqs=ssl.CERT_REQUIRED,
                        server_hostname=hostname,
                        assert_hostname=hostname,
                    )
                else:
                    pool = HTTPConnectionPool(host=address, port=port, maxsize=1, block=True)
                self._pools[key] = pool
        return pool

    def add_headers(self, request, **kwargs) -> None:
        parsed = urlsplit(request.url)
        hostname = parsed.hostname or ""
        host_header = f"[{hostname}]" if ":" in hostname else hostname
        port = parsed.port
        default_port = 443 if parsed.scheme.casefold() == "https" else 80
        if port is not None and port != default_port:
            host_header = f"{host_header}:{port}"
        request.headers["Host"] = host_header
        super().add_headers(request, **kwargs)

    def close(self) -> None:
        with self._pools_lock:
            pools = list(self._pools.values())
            self._pools.clear()
        for pool in pools:
            pool.close()
        super().close()


def _ensure_pinned_client(client) -> None:
    """Ensure real Requests sessions cannot fall back to DNS or ambient proxies."""
    if not hasattr(client, "mount"):
        return
    client.trust_env = False
    client.proxies.clear()
    current = client.get_adapter("http://")
    if not isinstance(current, _PinnedAddressAdapter):
        adapter = _PinnedAddressAdapter()
        client.mount("http://", adapter)
        client.mount("https://", adapter)


def _host_allowed(hostname: str, original_host: str) -> bool:
    first = hostname.casefold().rstrip(".")
    second = original_host.casefold().rstrip(".")
    if first == second:
        return True
    return first.removeprefix("www.") == second.removeprefix("www.")


def _domain_request_slot(db: Session, hostname: str) -> None:
    """Persist a per-domain request time so restarts do not reset the crawl rate."""
    interval = _env_float("EMAIL_DISCOVERY_DOMAIN_INTERVAL_SECONDS", 2.0, 0.0, 60.0)
    with _DOMAIN_LOCK:
        state = db.get(WebsiteDomainRateLimit, hostname)
        now = utcnow()
        if state and state.last_request_at:
            elapsed = (now - state.last_request_at).total_seconds()
            if elapsed < interval:
                time.sleep(interval - elapsed)
                now = utcnow()
        if state is None:
            state = WebsiteDomainRateLimit(hostname=hostname, last_request_at=now)
            db.add(state)
        else:
            state.last_request_at = now
        db.commit()


def _read_limited(response: requests.Response) -> bytes:
    total = 0
    parts: list[bytes] = []
    for part in response.iter_content(chunk_size=64 * 1024):
        if not part:
            continue
        total += len(part)
        if total > _MAX_BODY_BYTES:
            raise EmailDiscoveryError("Website response exceeded the 2 MB page limit.")
        parts.append(part)
    return b"".join(parts)


def _retry_wait(response: requests.Response) -> None:
    raw = response.headers.get("Retry-After", "")
    try:
        wait = float(raw)
    except (TypeError, ValueError):
        wait = _env_float("EMAIL_DISCOVERY_DOMAIN_INTERVAL_SECONDS", 2.0, 0.0, 60.0)
    time.sleep(min(15.0, max(0.0, wait)))


def _fetch_response(
    db: Session,
    client: requests.Session,
    url: str,
    original_host: str,
    *,
    robots: RobotFileParser | None = None,
) -> tuple[int, dict[str, str], bytes, str]:
    _ensure_pinned_client(client)
    retries = _env_int("EMAIL_DISCOVERY_MAX_RETRIES", 1, 0, 2)
    timeout = _env_float("EMAIL_DISCOVERY_TIMEOUT_SECONDS", 8.0, 1.0, 30.0)
    user_agent = _agent()
    current = url
    redirects = 0

    while True:
        parsed = urlsplit(current)
        hostname = (parsed.hostname or "").casefold()
        if parsed.scheme.casefold() not in {"http", "https"} or not hostname:
            raise EmailDiscoveryError("Website redirected to an unsupported URL; request skipped.")
        if not _host_allowed(hostname, original_host):
            raise EmailDiscoveryError("Website redirected outside its own host; request skipped.")
        try:
            literal_address = ipaddress.ip_address(hostname)
        except ValueError:
            literal_address = None
        if literal_address is not None and not literal_address.is_global:
            raise EmailDiscoveryError("Website host resolves to a non-public address; request skipped.")
        if robots is not None and not robots.can_fetch(user_agent, current):
            raise EmailDiscoveryError("The website's robots.txt disallows this page.")

        response: requests.Response | None = None
        for attempt in range(retries + 1):
            _domain_request_slot(db, hostname)
            try:
                response = client.get(
                    current,
                    headers={"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8"},
                    timeout=(min(4.0, timeout), timeout),
                    allow_redirects=False,
                    stream=True,
                )
            except requests.RequestException as exc:
                if attempt < retries:
                    time.sleep(_env_float("EMAIL_DISCOVERY_DOMAIN_INTERVAL_SECONDS", 2.0, 0.0, 60.0))
                    continue
                raise EmailDiscoveryError(f"Website request failed: {type(exc).__name__}.") from exc
            if response.status_code == 429 or 500 <= response.status_code <= 599:
                if attempt < retries:
                    _retry_wait(response)
                    response.close()
                    response = None
                    continue
            break

        if response is None:
            raise EmailDiscoveryError("Website request did not return a response.")
        status = response.status_code
        headers = {str(key): str(value) for key, value in response.headers.items()}
        if status in {301, 302, 303, 307, 308}:
            location = response.headers.get("Location")
            response.close()
            if not location or redirects >= _MAX_REDIRECTS:
                raise EmailDiscoveryError("Website redirect could not be followed safely.")
            current = urljoin(current, location)
            redirects += 1
            continue
        try:
            body = _read_limited(response)
        finally:
            response.close()
        return status, headers, body, current


def _robots_for(
    db: Session,
    client: requests.Session,
    base_url: str,
    hostname: str,
) -> RobotFileParser:
    cached = _ROBOTS_CACHE.get(hostname)
    if cached and time.time() - cached[0] < 6 * 60 * 60:
        return cached[1]
    parsed = urlsplit(base_url)
    robots_url = urlunsplit((parsed.scheme, parsed.netloc, "/robots.txt", "", ""))
    status, _, body, _ = _fetch_response(db, client, robots_url, hostname)
    if status in {404, 410}:
        lines: list[str] = []
    elif 200 <= status < 300:
        lines = body.decode("utf-8", errors="replace").splitlines()
    else:
        raise EmailDiscoveryError(f"Could not verify robots.txt (HTTP {status}); website skipped.")
    robot = RobotFileParser()
    robot.set_url(robots_url)
    robot.parse(lines)
    _ROBOTS_CACHE[hostname] = (time.time(), robot)
    return robot


def _email_type(context: str) -> str | None:
    lowered = context.casefold()
    for category, labels in _EMAIL_TYPE_LABELS:
        if any(label in lowered for label in labels):
            return category
    return None


def extract_public_emails(html: str | bytes, source_url: str) -> list[dict[str, str | None]]:
    """Extract only literal addresses visible as text or published in mailto links."""
    soup = BeautifulSoup(html, "html.parser")
    for node in soup(["script", "style", "noscript", "template"]):
        node.decompose()
    found: dict[str, dict[str, str | None]] = {}

    def add(raw_value: str, context: str, method: str) -> None:
        candidate = unquote(unescape(raw_value)).strip().strip(" \t\r\n<>()[]{}.,;:")
        if len(candidate) > 320 or not _EMAIL_RE.fullmatch(candidate):
            return
        local, domain = candidate.rsplit("@", 1)
        if not local or local.startswith(".") or local.endswith(".") or ".." in local or "." not in domain:
            return
        normalized = candidate.casefold()
        current = found.get(normalized)
        result = {
            "email": candidate,
            "source_url": source_url,
            "email_type": _email_type(context),
            "extraction_method": method,
        }
        if current is None or (current["email_type"] is None and result["email_type"] is not None):
            found[normalized] = result
        elif current["extraction_method"] != "mailto_link" and method == "mailto_link":
            found[normalized] = result

    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        if href.casefold().startswith("mailto:"):
            address_part = href[7:].split("?", 1)[0]
            context = anchor.parent.get_text(" ", strip=True) if anchor.parent else anchor.get_text(" ", strip=True)
            for address in address_part.split(","):
                add(address, context, "mailto_link")

    body_text = soup.get_text(" ", strip=True)
    for match in _EMAIL_RE.finditer(body_text):
        context = body_text[max(0, match.start() - 80):min(len(body_text), match.end() + 80)]
        add(match.group(0), context, "visible_text")
    return list(found.values())


def _is_internal_page(url: str, hostname: str) -> bool:
    parsed = urlsplit(url)
    return (
        parsed.scheme.casefold() in {"http", "https"}
        and bool(parsed.hostname)
        and _host_allowed(parsed.hostname, hostname)
    )


def _contact_pages(html: bytes, home_url: str, hostname: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    candidates: dict[str, list[str]] = {"contact": [], "about": []}
    denied = re.compile(r"/(?:login|log-in|signin|sign-in|register|account|oauth)(?:/|$)", re.IGNORECASE)
    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        target = urljoin(home_url, href)
        if not _is_internal_page(target, hostname):
            continue
        parsed = urlsplit(target)
        path = parsed.path or "/"
        if denied.search(path):
            continue
        label = (anchor.get_text(" ", strip=True) + " " + path).casefold()
        category = "contact" if any(term in label for term in ("contact", "get in touch", "reach us", "enquir", "inquir")) else (
            "about" if any(term in label for term in ("about", "our story", "who we are")) else None
        )
        if category:
            clean_url = urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))
            if clean_url not in candidates[category]:
                candidates[category].append(clean_url)
    ordered = (candidates["contact"][:1] + candidates["about"][:1])
    return ordered[:2]


def _looks_javascript_rendered(html: bytes) -> bool:
    soup = BeautifulSoup(html, "html.parser")
    body_text = soup.get_text(" ", strip=True) if soup else ""
    scripts = len(soup.find_all("script")) if soup else 0
    return len(body_text) < 160 and scripts >= 2


def _render_with_playwright(
    urls: list[str],
    db: Session,
    hostname: str,
    robots: RobotFileParser,
    client: requests.Session,
) -> list[tuple[str, bytes]]:
    """Render JS pages while fulfilling every browser request through the pinned HTTP client."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise EmailDiscoveryError(
            "This site appears to require JavaScript; optional Playwright browser support is not installed."
        ) from exc

    _ensure_pinned_client(client)
    rendered: list[tuple[str, bytes]] = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                args=["--host-resolver-rules=MAP * ~NOTFOUND"],
            )
            try:
                context = browser.new_context(
                    user_agent=_agent(),
                    service_workers="block",
                    accept_downloads=False,
                )
                page = context.new_page()
                timeout_ms = int(_env_float("EMAIL_DISCOVERY_TIMEOUT_SECONDS", 8.0, 1.0, 30.0) * 1000)
                page.set_default_navigation_timeout(timeout_ms)
                for url in urls[:2]:
                    request_count = {"value": 0}

                    def fulfill_pinned_resource(route) -> None:
                        request = route.request
                        if (
                            _is_internal_page(request.url, hostname)
                            and urlsplit(request.url).hostname
                            and _host_allowed(urlsplit(request.url).hostname or "", hostname)
                            and request.resource_type in {"document", "script", "xhr", "fetch"}
                            and request.method in {"GET", "HEAD"}
                            and request_count["value"] < 16
                        ):
                            request_count["value"] += 1
                            try:
                                status, headers, body, final_url = _fetch_response(
                                    db, client, request.url, hostname, robots=robots
                                )
                                if final_url != request.url:
                                    route.fulfill(status=302, headers={"location": final_url}, body=b"")
                                else:
                                    safe_headers = {
                                        key.casefold(): value
                                        for key, value in headers.items()
                                        if key.casefold() in {"content-type", "content-language", "cache-control"}
                                    }
                                    route.fulfill(
                                        status=status,
                                        headers=safe_headers,
                                        body=b"" if request.method == "HEAD" else body,
                                    )
                            except EmailDiscoveryError:
                                route.abort()
                        else:
                            route.abort()

                    page.route("**/*", fulfill_pinned_resource)
                    try:
                        page.goto(url, wait_until="domcontentloaded")
                        rendered.append((page.url, page.content().encode("utf-8")[:_MAX_BODY_BYTES]))
                    finally:
                        page.unroute("**/*", fulfill_pinned_resource)
                context.close()
            finally:
                browser.close()
    except EmailDiscoveryError:
        raise
    except Exception as exc:
        logger.info("Optional JavaScript rendering failed for host %s: %s", hostname, type(exc).__name__)
        raise EmailDiscoveryError(f"Optional JavaScript rendering failed: {type(exc).__name__}.") from exc
    return rendered


def _cache_result(
    db: Session,
    *,
    cache_key: str,
    canonical_url: str,
    status: str,
    emails: list[dict[str, str | None]],
    error_reason: str | None,
) -> None:
    now = utcnow()
    if status in {"failed", "blocked"}:
        ttl = _env_int("EMAIL_DISCOVERY_FAILURE_CACHE_TTL_SECONDS", 21_600, 300, 604_800)
    else:
        ttl = _env_int("EMAIL_DISCOVERY_CACHE_TTL_SECONDS", 2_592_000, 3_600, 7_776_000)
    entry = db.get(EmailDiscoveryCache, cache_key)
    if entry is None:
        entry = EmailDiscoveryCache(
            cache_key=cache_key,
            canonical_url=canonical_url[:1024],
            status=status,
            results=emails,
            error_message=(error_reason or "")[:1000] or None,
            checked_at=now,
            expires_at=now + timedelta(seconds=ttl),
        )
        db.add(entry)
    else:
        entry.canonical_url = canonical_url[:1024]
        entry.status = status
        entry.results = emails
        entry.error_message = (error_reason or "")[:1000] or None
        entry.checked_at = now
        entry.expires_at = now + timedelta(seconds=ttl)
    db.commit()


def discover_emails_for_website(db: Session, website: str) -> EmailSiteResult:
    """Read a homepage and a small set of contact/about pages, with robots and cache."""
    raw = (website or "").strip()
    try:
        canonical_url, cache_key = _canonical_website(raw)
    except EmailDiscoveryError as exc:
        return EmailSiteResult("failed", [], 0, False, error_reason=str(exc))

    now = utcnow()
    cached = db.get(EmailDiscoveryCache, cache_key)
    if cached is not None and cached.expires_at > now:
        return EmailSiteResult(
            status=cached.status,
            emails=list(cached.results or []),
            pages_checked=0,
            website_accessed=cached.status in {"found", "no_email"},
            was_cached=True,
            error_reason=cached.error_message,
        )

    parsed = urlsplit(canonical_url)
    hostname = (parsed.hostname or "").casefold()
    emails: dict[str, dict[str, str | None]] = {}
    pages_checked = 0
    accessed = False
    error_reasons: list[str] = []
    client = requests.Session()
    _ensure_pinned_client(client)
    try:
        robots = _robots_for(db, client, canonical_url, hostname)
        if not robots.can_fetch(_agent(), canonical_url):
            raise EmailDiscoveryError("The website's robots.txt disallows homepage access.")

        timeout = _env_float("EMAIL_DISCOVERY_TIMEOUT_SECONDS", 8.0, 1.0, 30.0)
        home_status, home_headers, home_body, home_final_url = _fetch_response(
            db, client, canonical_url, hostname, robots=robots
        )
        pages_checked += 1
        if home_status in {401, 403}:
            raise EmailDiscoveryError(f"Website denied access (HTTP {home_status}); no bypass was attempted.")
        if not 200 <= home_status < 300:
            raise EmailDiscoveryError(f"Homepage returned HTTP {home_status}.")
        content_type = home_headers.get("Content-Type", "").casefold()
        if content_type and not any(kind in content_type for kind in ("text/html", "application/xhtml+xml", "text/plain")):
            raise EmailDiscoveryError("Homepage did not return readable HTML or text.")
        accessed = True
        for item in extract_public_emails(home_body, home_final_url):
            emails[str(item["email"]).casefold()] = item

        contact_urls = _contact_pages(home_body, home_final_url, hostname)
        page_bodies: list[tuple[str, bytes]] = [(home_final_url, home_body)]
        max_pages = _env_int("EMAIL_DISCOVERY_MAX_PAGES", 3, 1, 5)
        for page_url in contact_urls[:max_pages - 1]:
            try:
                status, headers, body, final_url = _fetch_response(
                    db, client, page_url, hostname, robots=robots
                )
                pages_checked += 1
                content_type = headers.get("Content-Type", "").casefold()
                readable_content = not content_type or any(
                    kind in content_type for kind in ("text/html", "application/xhtml+xml", "text/plain")
                )
                if 200 <= status < 300 and readable_content:
                    page_bodies.append((final_url, body))
                    for item in extract_public_emails(body, final_url):
                        key = str(item["email"]).casefold()
                        if key not in emails or (emails[key]["email_type"] is None and item["email_type"] is not None):
                            emails[key] = item
                elif status in {401, 403}:
                    error_reasons.append(f"{page_url}: access denied (HTTP {status}); no bypass was attempted")
                elif status not in {404, 410}:
                    error_reasons.append(f"{page_url}: HTTP {status}")
            except EmailDiscoveryError as exc:
                if "robots.txt disallows" not in str(exc):
                    error_reasons.append(f"{page_url}: {exc}")

        if not emails and any(_looks_javascript_rendered(body) for _, body in page_bodies):
            try:
                rendered_pages = _render_with_playwright(
                    [url for url, body in page_bodies if _looks_javascript_rendered(body)][:2],
                    db,
                    hostname,
                    robots,
                    client,
                )
                pages_checked += len(rendered_pages)
                for rendered_url, rendered_html in rendered_pages:
                    for item in extract_public_emails(rendered_html, rendered_url):
                        emails[str(item["email"]).casefold()] = item
            except EmailDiscoveryError as exc:
                error_reasons.append(str(exc))

        result_emails = list(emails.values())
        result_status = "found" if result_emails else "no_email"
        reason = "; ".join(error_reasons)[:1000] or None
        _cache_result(
            db,
            cache_key=cache_key,
            canonical_url=canonical_url,
            status=result_status,
            emails=result_emails,
            error_reason=reason,
        )
        return EmailSiteResult(result_status, result_emails, pages_checked, accessed, error_reason=reason)
    except EmailDiscoveryError as exc:
        reason = str(exc)[:1000]
        result_status = "blocked" if "robots.txt disallows" in reason or "outside its own host" in reason or "non-public address" in reason else "failed"
        logger.info("Public email lookup skipped for host %s: %s", hostname, reason)
        _cache_result(
            db,
            cache_key=cache_key,
            canonical_url=canonical_url,
            status=result_status,
            emails=[],
            error_reason=reason,
        )
        return EmailSiteResult(result_status, [], pages_checked, accessed, error_reason=reason)
    except Exception as exc:
        logger.exception("Unexpected email discovery failure for host %s", hostname)
        reason = f"Unexpected website processing error: {type(exc).__name__}."
        _cache_result(
            db,
            cache_key=cache_key,
            canonical_url=canonical_url,
            status="failed",
            emails=[],
            error_reason=reason,
        )
        return EmailSiteResult("failed", [], pages_checked, accessed, error_reason=reason)
    finally:
        client.close()
