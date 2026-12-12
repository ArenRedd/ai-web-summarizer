"""Web page fetching and clean text extraction with SSRF protection, retries, and block detection."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import random
import re
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

logger = logging.getLogger(__name__)

MAX_URL_LENGTH = 2048
MAX_REDIRECTS = 5
REQUEST_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MB
MIN_EXTRACTED_CHARS = 200
MAX_EXTRACTED_CHARS = 12_000

# Transient retry settings adapted from velmax-main RetryPolicy.
MAX_FETCH_ATTEMPTS = 2
RETRY_BASE_DELAY_SECONDS = 0.5
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
STOP_STATUS_CODES = {400, 401, 403, 404}

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
}
# Non-web service ports blocked as part of SSRF hardening (from velmax-main SecurityConfig).
BLOCKED_PORTS = {21, 22, 23, 25, 110, 143, 445, 993, 995, 3306, 5432, 6379, 27017}

STRIP_TAGS = [
    "script",
    "style",
    "noscript",
    "nav",
    "footer",
    "header",
    "aside",
    "form",
    "iframe",
    "svg",
]
CONTENT_TAGS = ["h1", "h2", "h3", "h4", "p", "li"]
HEADING_TAGS = {"h1", "h2", "h3", "h4"}
REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}

# Signatures adapted from velmax-main FailureClassifier for clearer diagnostics.
BOT_BLOCK_SIGNATURES = (
    "just a moment",
    "cf-browser-verification",
    "enable javascript and cookies to continue",
    "verify you are human",
    "please verify you are a human",
    "unusual traffic from your computer",
    "attention required! | cloudflare",
    "access denied",
    "bot detected",
    "perimeterx",
    "datadome",
)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
}


class URLValidationError(Exception):
    """Raised when the input URL is malformed or targets a blocked network."""


class ScrapeError(Exception):
    """Raised when fetching or extracting content from a webpage fails."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ScrapedPage:
    """Structured result from scraping and extracting a webpage."""

    url: str
    title: str
    text: str
    word_count: int


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if the IP is private, loopback, link-local, reserved, or non-global."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        if _is_disallowed_ip(ip_obj.ipv4_mapped):
            return True

    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    )


def _check_hostname_string(hostname: str) -> None:
    """Reject empty or local-only hostnames before DNS lookup."""
    normalized = hostname.rstrip(".").lower()
    if not normalized:
        raise URLValidationError("URL must include a valid hostname.")

    if (
        normalized in BLOCKED_HOSTNAMES
        or normalized.endswith(".localhost")
        or normalized.endswith(".local")
        or normalized.endswith(".internal")
    ):
        raise URLValidationError("Access to localhost or internal hostnames is not allowed.")


def _validate_url_syntax(raw_url: str) -> tuple[str, str, int]:
    """Validate URL format, scheme, length, ports, and return (clean_url, hostname, port)."""
    url = raw_url.replace("\x00", "").strip()
    if not url:
        raise URLValidationError("URL cannot be empty.")

    if len(url) > MAX_URL_LENGTH:
        raise URLValidationError(f"URL exceeds maximum length of {MAX_URL_LENGTH} characters.")

    if any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise URLValidationError("URL contains invalid whitespace or control characters.")

    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise URLValidationError("Only http:// and https:// URLs are supported.")

    if parsed.username or parsed.password:
        raise URLValidationError("URLs containing embedded credentials are not allowed.")

    if not parsed.netloc or not parsed.hostname:
        raise URLValidationError("Invalid URL format: missing host.")

    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise URLValidationError("Invalid URL port number.") from exc

    if port in BLOCKED_PORTS:
        raise URLValidationError(f"Access to port {port} is not allowed.")

    _check_hostname_string(parsed.hostname)
    return url, parsed.hostname, port


async def validate_and_resolve_url(raw_url: str) -> str:
    """Validate URL syntax and verify all resolved IPs are public/global."""
    clean_url, hostname, port = _validate_url_syntax(raw_url)

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            raise URLValidationError(
                "Access to private, loopback, or reserved IP addresses is not allowed."
            )
        return clean_url

    try:
        addr_info = await asyncio.to_thread(
            socket.getaddrinfo, hostname, port, type=socket.SOCK_STREAM
        )
    except socket.gaierror as exc:
        raise ScrapeError(
            f"Could not resolve hostname '{hostname}'.",
            status_code=502,
        ) from exc

    if not addr_info:
        raise ScrapeError(f"Could not resolve hostname '{hostname}'.", status_code=502)

    for entry in addr_info:
        ip_str = entry[4][0]
        ip_clean = ip_str.split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(ip_clean)
        except ValueError as exc:
            raise URLValidationError("Hostname resolved to an invalid IP address.") from exc

        if _is_disallowed_ip(resolved_ip):
            raise URLValidationError(
                "Access to private, loopback, link-local, or reserved IP addresses is not allowed."
            )

    return clean_url


def _format_http_status_error(status_code: int) -> str:
    """Return a user-friendly error message for non-success HTTP status codes."""
    if status_code in {401, 403}:
        return f"Target page blocked automated access or requires login (HTTP {status_code})."
    if status_code == 404:
        return "Target page was not found (HTTP 404)."
    if status_code == 429:
        return "Target website rate-limited our request (HTTP 429). Try again later."
    return f"Target website returned an error (HTTP {status_code})."


async def _fetch_once(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    """Perform a single fetch attempt with manual SSRF-checked redirects and size cap."""
    current_url = await validate_and_resolve_url(url)

    for redirect_count in range(MAX_REDIRECTS + 1):
        async with client.stream("GET", current_url, headers=DEFAULT_HEADERS) as response:
            if response.status_code in REDIRECT_STATUS_CODES:
                location = response.headers.get("location")
                if not location:
                    raise ScrapeError(
                        "Target page returned a redirect without a destination.",
                        status_code=502,
                    )
                if redirect_count >= MAX_REDIRECTS:
                    raise ScrapeError(
                        f"Target page exceeded the maximum of {MAX_REDIRECTS} redirects.",
                        status_code=502,
                    )
                next_url = urljoin(str(response.url), location)
                current_url = await validate_and_resolve_url(next_url)
                continue

            if response.status_code >= 400:
                raise ScrapeError(
                    _format_http_status_error(response.status_code),
                    status_code=502,
                )

            raw_content_type = response.headers.get("content-type", "")
            media_type = raw_content_type.split(";", 1)[0].strip().lower()
            if media_type not in ALLOWED_CONTENT_TYPES:
                raise ScrapeError(
                    f"Unsupported content type '{media_type or 'unknown'}'. "
                    "Only HTML pages can be summarized.",
                    status_code=422,
                )

            content_length_header = response.headers.get("content-length")
            if content_length_header and content_length_header.isdigit():
                if int(content_length_header) > MAX_RESPONSE_BYTES:
                    raise ScrapeError(
                        "Page exceeds the 2 MB maximum size limit.",
                        status_code=422,
                    )

            chunks: list[bytes] = []
            total_bytes = 0
            async for chunk in response.aiter_bytes():
                total_bytes += len(chunk)
                if total_bytes > MAX_RESPONSE_BYTES:
                    raise ScrapeError(
                        "Page exceeds the 2 MB maximum size limit.",
                        status_code=422,
                    )
                chunks.append(chunk)

            encoding = response.encoding or "utf-8"
            html_text = b"".join(chunks).decode(encoding, errors="replace")
            return str(response.url), html_text

    raise ScrapeError("Failed to fetch page after following redirects.", status_code=502)


def _is_retryable_scrape_error(exc: ScrapeError) -> bool:
    """Return True if an upstream HTTP ScrapeError represents a transient failure."""
    msg = str(exc)
    return any(f"HTTP {code}" in msg for code in RETRYABLE_STATUS_CODES)


async def fetch_html(url: str) -> tuple[str, str]:
    """Fetch an HTML page with SSRF-checked redirects, 2 MB cap, and transient retries."""
    await validate_and_resolve_url(url)

    timeout = httpx.Timeout(REQUEST_TIMEOUT_SECONDS)
    last_error: ScrapeError | None = None

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for attempt in range(1, MAX_FETCH_ATTEMPTS + 1):
            try:
                return await _fetch_once(client, url)
            except URLValidationError:
                raise
            except ScrapeError as exc:
                last_error = exc
                if attempt < MAX_FETCH_ATTEMPTS and _is_retryable_scrape_error(exc):
                    delay = RETRY_BASE_DELAY_SECONDS * attempt + random.uniform(0.05, 0.25)
                    logger.info("Transient HTTP failure (%s); retrying in %.2fs", exc, delay)
                    await asyncio.sleep(delay)
                    continue
                raise
            except httpx.TimeoutException as exc:
                last_error = ScrapeError(
                    "Timed out while waiting for the target website to respond.",
                    status_code=502,
                )
                if attempt < MAX_FETCH_ATTEMPTS:
                    delay = RETRY_BASE_DELAY_SECONDS * attempt + random.uniform(0.05, 0.25)
                    logger.info("Request timeout; retrying in %.2fs", delay)
                    await asyncio.sleep(delay)
                    continue
                raise last_error from exc
            except httpx.RequestError as exc:
                last_error = ScrapeError(
                    f"Could not connect to the target website: {exc.__class__.__name__}.",
                    status_code=502,
                )
                if attempt < MAX_FETCH_ATTEMPTS:
                    delay = RETRY_BASE_DELAY_SECONDS * attempt + random.uniform(0.05, 0.25)
                    logger.info("Transient network error (%s); retrying in %.2fs", exc.__class__.__name__, delay)
                    await asyncio.sleep(delay)
                    continue
                raise last_error from exc

    if last_error is not None:
        raise last_error
    raise ScrapeError("Failed to fetch page.", status_code=502)


def _collapse_whitespace(text: str) -> str:
    """Collapse consecutive whitespace characters into single spaces."""
    return re.sub(r"\s+", " ", text).strip()


def _has_selected_ancestor(element: Tag, root: Tag) -> bool:
    """Return True if element has an ancestor inside root that is already a content tag."""
    selected = set(CONTENT_TAGS)
    for parent in element.parents:
        if parent is root:
            break
        if isinstance(parent, Tag) and parent.name in selected:
            return True
    return False


def _collect_container_lines(container: Tag) -> list[str]:
    """Extract clean, non-duplicate text lines from headings, paragraphs, and list items."""
    lines: list[str] = []
    seen_last: str | None = None

    for element in container.find_all(CONTENT_TAGS):
        if _has_selected_ancestor(element, container):
            continue

        cleaned = _collapse_whitespace(element.get_text(" ", strip=True))
        min_length = 3 if element.name in HEADING_TAGS else 20
        if len(cleaned) < min_length:
            continue

        if cleaned == seen_last:
            continue

        lines.append(cleaned)
        seen_last = cleaned

    return lines


def _truncate_text(text: str, max_chars: int = MAX_EXTRACTED_CHARS) -> str:
    """Truncate extracted text cleanly without breaking mid-word when possible."""
    if len(text) <= max_chars:
        return text

    truncated = text[:max_chars]
    last_space = truncated.rfind(" ")
    if last_space > int(max_chars * 0.8):
        truncated = truncated[:last_space]
    return truncated.rstrip()


def _detect_bot_block(html: str, title: str) -> bool:
    """Detect common anti-bot / JavaScript challenge pages when extraction is thin."""
    haystack = f"{title}\n{html[:8000]}".lower()
    return any(sig in haystack for sig in BOT_BLOCK_SIGNATURES)


def extract_main_text(html: str, final_url: str) -> ScrapedPage:
    """Parse HTML and extract title, readable body text, and word count."""
    soup = BeautifulSoup(html, "lxml")

    title_tag = soup.find("title")
    raw_title = _collapse_whitespace(title_tag.get_text(" ", strip=True)) if title_tag else ""
    fallback_title = urlsplit(final_url).hostname or "Untitled Page"
    title = raw_title or fallback_title

    for tag in soup.find_all(STRIP_TAGS):
        tag.decompose()

    candidates: list[Tag | None] = [
        soup.find("article"),
        soup.find("main"),
        soup.body,
        soup,
    ]

    best_lines: list[str] = []
    best_length = 0

    for candidate in candidates:
        if candidate is None:
            continue
        lines = _collect_container_lines(candidate)
        joined_length = sum(len(line) for line in lines)
        if joined_length >= MIN_EXTRACTED_CHARS:
            best_lines = lines
            best_length = joined_length
            break
        if joined_length > best_length:
            best_lines = lines
            best_length = joined_length

    extracted_text = "\n".join(best_lines).strip()
    if len(extracted_text) < MIN_EXTRACTED_CHARS:
        if _detect_bot_block(html, title):
            raise ScrapeError(
                "Target site returned a bot-protection or JavaScript challenge page.",
                status_code=422,
            )
        raise ScrapeError(
            "Page has little readable text, it may require JavaScript or block bots",
            status_code=422,
        )

    word_count = len(extracted_text.split())
    truncated_text = _truncate_text(extracted_text, MAX_EXTRACTED_CHARS)

    return ScrapedPage(
        url=final_url,
        title=title,
        text=truncated_text,
        word_count=word_count,
    )


async def scrape_webpage(url: str) -> ScrapedPage:
    """Validate, fetch, and extract readable text from a webpage URL."""
    logger.info("Scraping URL host=%s", urlsplit(url.strip()).hostname or "unknown")
    final_url, html = await fetch_html(url)
    page = extract_main_text(html, final_url)
    logger.info(
        "Scraped host=%s word_count=%d extracted_chars=%d",
        urlsplit(final_url).hostname or "unknown",
        page.word_count,
        len(page.text),
    )
    return page
