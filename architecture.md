# AI Web Page Summarizer — System Architecture

> Companion document to the interactive explorer in [`architecture.html`](architecture.html).

## 1. Component Map (7 Components)

| Component | Module / Location | Role | Runtime Host |
| --- | --- | --- | --- |
| **User Browser** | Client UA + `localStorage` | Pastes URLs, browses recent conversation tree, toggles view modes | User device |
| **Glass Iris UI** | `frontend/index.html` | Zero-build single-file vanilla HTML/CSS/JS app with chat & overview modes | Vercel (`summarize.anandram.me`) / `:5173` |
| **FastAPI Ingress** | `backend/main.py` | CORS allowlist, sliding-window rate limiter (10 req/min/IP), Pydantic validation | Render (`ai-web-summarizer-obj6.onrender.com`) / `:8000` |
| **SummaryCache** | `SummaryCache` (`backend/main.py`) | Thread-safe in-memory LRU `OrderedDict` (max 100 entries, 600s TTL) | In-process Python |
| **SSRF Scraper** | `backend/scraper.py` | Syntax check, DNS resolution guard, global-IP enforcement, BeautifulSoup + `lxml` extraction | In-process Python |
| **Target Webpage** | Public HTTP/HTTPS Origin | External webpage fetched via streamed `httpx` client (2 MB max, <= 5 redirects) | Public Internet |
| **AI Summarizer** | `backend/summarizer.py` | Calls Groq SDK (`llama-3.3-70b-versatile`) with NVIDIA NIM (`nemotron-3.5-bolt-e4b`) fallback | External HTTPS Inference API |

## 2. Primary Flows

1. **Summarize URL (`POST /api/summarize`)**: Browser submits URL -> FastAPI checks rate limit & `SummaryCache` -> SSRF validator resolves DNS and verifies global IP -> `httpx` streams <= 2 MB HTML across <= 5 validated redirects -> BeautifulSoup extracts 200..12,000 readable characters -> Groq / NVIDIA NIM returns overview + key bullets -> cached under both requested and canonical URLs.
2. **Cache Hit Fast Path**: Repeat requests within 600 seconds return directly from `SummaryCache` with zero external HTTP calls or LLM tokens.
3. **SSRF & Rate Guard**: Private IPs (`127.0.0.1`, `10.x`, `169.254.169.254`), `.local`/`.internal` suffixes, and risky service ports return `HTTP 400`; bursts past 10 req/min return `HTTP 429`.
4. **Health Probe (`GET /health`)**: System Overview tab pings `/health` and measures round-trip latency.
