"""FastAPI entrypoint for the AI Web Page Summarizer backend."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import OrderedDict, defaultdict, deque
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from scraper import ScrapeError, URLValidationError, scrape_webpage
from summarizer import SummarizationError, summarize_text, validate_ai_config

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("ai_web_summarizer.api")

RATE_LIMIT_MAX_REQUESTS = 10
RATE_LIMIT_WINDOW_SECONDS = 60
SUMMARY_CACHE_MAX_ENTRIES = 100
SUMMARY_CACHE_TTL_SECONDS = 600  # 10 minutes
DEFAULT_ALLOWED_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"


class SummarizeRequest(BaseModel):
    """Request payload containing the target webpage URL."""

    url: str


class SummarizeResponse(BaseModel):
    """Successful summarization payload returned to the client."""

    url: str
    title: str
    summary: str
    word_count: int


class HealthResponse(BaseModel):
    """Health check response payload."""

    status: str


class InMemoryRateLimiter:
    """Simple sliding-window per-IP rate limiter for protecting free API quotas."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._requests: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def check(self, client_ip: str) -> tuple[bool, int]:
        """Record a request if allowed; return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds

        async with self._lock:
            timestamps = self._requests[client_ip]
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - timestamps[0])) + 1)
                return False, retry_after

            timestamps.append(now)
            return True, 0


class SummaryCache:
    """Bounded in-memory TTL cache for recent webpage summaries (adapted from velmax-main)."""

    def __init__(self, max_entries: int, ttl_seconds: int) -> None:
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._entries: OrderedDict[str, tuple[float, SummarizeResponse]] = OrderedDict()
        self._lock = asyncio.Lock()

    @staticmethod
    def _normalize_key(url: str) -> str:
        return url.strip()

    async def get(self, url: str) -> SummarizeResponse | None:
        """Return cached summary if present and unexpired."""
        key = self._normalize_key(url)
        now = time.monotonic()

        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None

            expires_at, response = entry
            if now >= expires_at:
                del self._entries[key]
                return None

            self._entries.move_to_end(key)
            return response

    async def set(self, url: str, response: SummarizeResponse) -> None:
        """Store a summary response under both requested and canonical final URLs."""
        now = time.monotonic()
        expires_at = now + self.ttl_seconds

        async with self._lock:
            for key in {self._normalize_key(url), self._normalize_key(response.url)}:
                self._entries[key] = (expires_at, response)
                self._entries.move_to_end(key)

            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)


def parse_allowed_origins() -> list[str]:
    """Parse comma-separated CORS origins from ALLOWED_ORIGINS, rejecting wildcards."""
    raw = os.getenv("ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS)
    origins: list[str] = []
    for item in raw.split(","):
        origin = item.strip().rstrip("/")
        if not origin:
            continue
        if origin == "*":
            logger.warning("Ignoring wildcard '*' in ALLOWED_ORIGINS; specify explicit origins.")
            continue
        origins.append(origin)

    if not origins:
        origins = ["http://localhost:5173"]
    return origins


def get_client_ip(request: Request) -> str:
    """Resolve client IP from X-Forwarded-For (behind proxy) or socket peer."""
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        first_ip = forwarded_for.split(",", 1)[0].strip()
        if first_ip:
            return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Fail fast at startup if required AI API credentials are missing."""
    validate_ai_config()
    logger.info("Backend startup complete. Allowed CORS origins: %s", parse_allowed_origins())
    yield


app = FastAPI(
    title="AI Web Page Summarizer API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=parse_allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)

rate_limiter = InMemoryRateLimiter(
    max_requests=RATE_LIMIT_MAX_REQUESTS,
    window_seconds=RATE_LIMIT_WINDOW_SECONDS,
)
summary_cache = SummaryCache(
    max_entries=SUMMARY_CACHE_MAX_ENTRIES,
    ttl_seconds=SUMMARY_CACHE_TTL_SECONDS,
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Ensure Pydantic request validation errors return { "detail": "message" }."""
    first_error = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(part) for part in first_error.get("loc", []) if part != "body")
    msg = first_error.get("msg", "Invalid request body.")
    detail = f"Validation error ({field}): {msg}" if field else f"Validation error: {msg}"
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    """Ensure HTTPException responses always return { "detail": "message" }."""
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
    return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=exc.headers)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch unexpected errors without leaking stack traces or secrets."""
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc.__class__.__name__)
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected server error occurred. Please try again later."},
    )


@app.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Lightweight health check endpoint for Render."""
    return HealthResponse(status="ok")


@app.post("/api/summarize", response_model=SummarizeResponse)
async def summarize_webpage(payload: SummarizeRequest, request: Request) -> SummarizeResponse:
    """Scrape a public webpage URL and return an AI-generated summary."""
    client_ip = get_client_ip(request)
    allowed, retry_after = await rate_limiter.check(client_ip)
    if not allowed:
        logger.warning("Rate limit exceeded for client_ip=%s", client_ip)
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded (10 requests/minute). Please wait before trying again.",
            headers={"Retry-After": str(retry_after)},
        )

    started_at = time.monotonic()
    try:
        cached = await summary_cache.get(payload.url)
        if cached is not None:
            logger.info("Summary cache hit; returning cached result.")
            return cached

        scraped = await scrape_webpage(payload.url)
        summary = await summarize_text(scraped.title, scraped.text)
    except URLValidationError as exc:
        logger.info("Rejected invalid URL from client_ip=%s: %s", client_ip, exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ScrapeError as exc:
        logger.warning("Scrape failed (status=%s): %s", exc.status_code, exc)
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except SummarizationError as exc:
        logger.warning("Summarization failed (status=%s): %s", exc.status_code, exc)
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    result = SummarizeResponse(
        url=scraped.url,
        title=scraped.title,
        summary=summary,
        word_count=scraped.word_count,
    )
    await summary_cache.set(payload.url, result)

    elapsed_ms = int((time.monotonic() - started_at) * 1000)
    logger.info("Summarized url_words=%d duration_ms=%d", scraped.word_count, elapsed_ms)
    return result
