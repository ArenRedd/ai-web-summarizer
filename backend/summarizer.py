"""AI summarization service using the official Groq Python SDK (with optional NVIDIA NIM fallback)."""

from __future__ import annotations

import logging
import os

import groq
import httpx

logger = logging.getLogger(__name__)

DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
DEFAULT_NVIDIA_MODEL = "nvidia/nemotron-3.5-bolt-e4b"
NVIDIA_CHAT_COMPLETIONS_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

AI_TIMEOUT_SECONDS = 30.0
AI_TEMPERATURE = 0.3
AI_MAX_TOKENS = 700

SYSTEM_PROMPT = (
    "You are a concise, factual webpage summarization assistant. "
    "Summarize ONLY the provided text. Do not invent facts, statistics, or external information. "
    "If the text lacks details on a topic, do not guess.\n\n"
    "Format your output strictly as:\n"
    "1. A clear 2-3 sentence overview paragraph.\n"
    "2. A blank line followed by 3-5 key bullet points, each beginning with '- '."
)


class SummarizationError(Exception):
    """Raised when the AI provider fails to produce a summary."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def get_active_provider() -> tuple[str, str, str]:
    """Return (provider_name, api_key, model) or raise RuntimeError if unconfigured."""
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key:
        model = os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
        return "groq", groq_key, model

    nvidia_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if nvidia_key:
        model = os.getenv("NVIDIA_MODEL", DEFAULT_NVIDIA_MODEL).strip() or DEFAULT_NVIDIA_MODEL
        return "nvidia", nvidia_key, model

    raise RuntimeError(
        "Missing AI API key: GROQ_API_KEY environment variable is required "
        "(or set NVIDIA_API_KEY for NVIDIA NIM). Configure it in backend/.env before starting."
    )


def validate_ai_config() -> tuple[str, str]:
    """Validate startup AI configuration without exposing secrets."""
    provider, _, model = get_active_provider()
    logger.info("AI provider configured: provider=%s model=%s", provider, model)
    return provider, model


def _build_user_prompt(title: str, text: str) -> str:
    """Format the scraped title and content for the chat completion call."""
    return f"Page Title: {title}\n\nWebpage Content:\n{text}"


async def _summarize_with_groq(api_key: str, model: str, title: str, text: str) -> str:
    """Generate a summary using the official Groq Python SDK."""
    client = groq.AsyncGroq(api_key=api_key, timeout=AI_TIMEOUT_SECONDS)
    try:
        completion = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": _build_user_prompt(title, text)},
            ],
            temperature=AI_TEMPERATURE,
            max_tokens=AI_MAX_TOKENS,
        )
    except groq.AuthenticationError as exc:
        logger.error("Groq authentication failed.")
        raise SummarizationError(
            "AI service authentication failed. Please check the server's GROQ_API_KEY configuration.",
            status_code=500,
        ) from exc
    except groq.RateLimitError as exc:
        logger.warning("Groq rate limit hit.")
        raise SummarizationError(
            "AI service is currently rate-limited. Please wait a moment and try again.",
            status_code=429,
        ) from exc
    except groq.APITimeoutError as exc:
        logger.warning("Groq request timed out.")
        raise SummarizationError(
            "AI summarization timed out. Please try again.",
            status_code=504,
        ) from exc
    except groq.APIConnectionError as exc:
        logger.warning("Groq connection error.")
        raise SummarizationError(
            "Could not reach the AI summarization service. Please try again later.",
            status_code=502,
        ) from exc
    except groq.APIStatusError as exc:
        logger.error("Groq API returned status=%s", exc.status_code)
        raise SummarizationError(
            "AI summarization service returned an unexpected error. Please try again.",
            status_code=502,
        ) from exc
    except groq.GroqError as exc:
        logger.error("Groq SDK error: %s", exc.__class__.__name__)
        raise SummarizationError(
            "Failed to generate summary from AI service.",
            status_code=502,
        ) from exc
    finally:
        await client.close()

    if not completion.choices or not completion.choices[0].message.content:
        raise SummarizationError("AI service returned an empty summary.", status_code=502)

    return completion.choices[0].message.content.strip()


async def _summarize_with_nvidia(api_key: str, model: str, title: str, text: str) -> str:
    """Generate a summary using the OpenAI-compatible NVIDIA NIM endpoint."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _build_user_prompt(title, text)},
        ],
        "temperature": AI_TEMPERATURE,
        "max_tokens": AI_MAX_TOKENS,
    }

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(AI_TIMEOUT_SECONDS)) as client:
            response = await client.post(
                NVIDIA_CHAT_COMPLETIONS_URL,
                headers=headers,
                json=payload,
            )
    except httpx.TimeoutException as exc:
        logger.warning("NVIDIA NIM request timed out.")
        raise SummarizationError(
            "AI summarization timed out. Please try again.",
            status_code=504,
        ) from exc
    except httpx.RequestError as exc:
        logger.warning("NVIDIA NIM connection error: %s", exc.__class__.__name__)
        raise SummarizationError(
            "Could not reach the AI summarization service. Please try again later.",
            status_code=502,
        ) from exc

    if response.status_code in {401, 403}:
        logger.error("NVIDIA NIM authentication failed.")
        raise SummarizationError(
            "AI service authentication failed. Please check the server's API key configuration.",
            status_code=500,
        )
    if response.status_code == 429:
        logger.warning("NVIDIA NIM rate limit hit.")
        raise SummarizationError(
            "AI service is currently rate-limited. Please wait a moment and try again.",
            status_code=429,
        )
    if response.status_code >= 400:
        logger.error("NVIDIA NIM returned status=%s", response.status_code)
        raise SummarizationError(
            "AI summarization service returned an unexpected error. Please try again.",
            status_code=502,
        )

    data = response.json()
    choices = data.get("choices") or []
    content = (choices[0].get("message", {}).get("content") or "") if choices else ""
    if not content.strip():
        raise SummarizationError("AI service returned an empty summary.", status_code=502)

    return content.strip()


async def summarize_text(title: str, text: str) -> str:
    """Summarize extracted webpage text using the configured free AI provider."""
    try:
        provider, api_key, model = get_active_provider()
    except RuntimeError as exc:
        raise SummarizationError(str(exc), status_code=500) from exc

    if provider == "groq":
        return await _summarize_with_groq(api_key, model, title, text)
    return await _summarize_with_nvidia(api_key, model, title, text)
