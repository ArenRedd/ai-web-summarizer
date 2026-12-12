# AI Web Page Summarizer

![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-Llama%203.3%2070B-f55036?style=flat-square)
![Security](https://img.shields.io/badge/SSRF-Protected-10b981?style=flat-square)
[![Interactive Architecture](https://img.shields.io/badge/Interactive-Architecture-8b5cf6?style=flat-square)](https://arenredd.github.io/ai-web-summarizer/architecture.html)

A full-stack web application that accepts any public webpage URL, extracts its main readable content on the backend with SSRF protections, and generates a concise overview plus key bullet points using a free AI inference API.

**Live Demo:** [https://summarize.anandram.me](https://summarize.anandram.me) ([Vercel fallback](https://frontend-mu-fawn-86.vercel.app))  
**Backend API:** [https://ai-web-summarizer-obj6.onrender.com/health](https://ai-web-summarizer-obj6.onrender.com/health)

---

## Live Walkthrough

<p align="center">
  <img src="docs/demo.gif" alt="AI Web Page Summarizer Walkthrough" width="820" />
</p>

<p align="center">
  <img src="https://media.giphy.com/media/TAywY9f1YFila/giphy.gif" alt="Neural AI Engine Vibe" width="380" />
</p>

---

## Architecture

> **Interactive Architecture:** Click the diagram below to open the [live interactive architecture explorer](https://arenredd.github.io/ai-web-summarizer/architecture.html) (`architecture.html`), or read [`architecture.md`](architecture.md) for the full component breakdown.

<p align="center">
  <a href="https://arenredd.github.io/ai-web-summarizer/architecture.html">
    <img src="docs/architecture.svg" alt="AI Web Page Summarizer Architecture Diagram" width="100%" />
  </a>
</p>

---

## Features

- **Clean Content Extraction:** Strips navigation, scripts, ads, sidebars, and footers using BeautifulSoup (`lxml`), prioritizing `<article>` or `<main>` content.
- **Grounded AI Summaries:** Produces a 2–3 sentence overview followed by 3–5 factual bullet points using Groq's free-tier `llama-3.3-70b-versatile` model (with optional NVIDIA NIM fallback).
- **SSRF & Size Protections:** Validates schemes (`http`/`https`), enforces URL length limits, rejects embedded credentials and non-web service ports (`22`, `25`, `3306`, `5432`, `6379`, etc.), blocks `localhost` and private/loopback/link-local/reserved IPs before requests and across redirects, checks `Content-Type`, and caps downloads at 2 MB.
- **Transient Retries, Block Detection & Caching:** Automatically retries transient upstream failures (`408`/`429`/`5xx`/timeouts), identifies bot-protection/JavaScript challenge pages, and serves repeat URL requests from an in-memory 10-minute TTL cache to conserve AI quota.
- **Rate Limiting & Error Handling:** In-memory per-IP sliding-window rate limiter (10 requests/minute) and consistent JSON `{ "detail": "message" }` error responses.
- **Responsive Accessible UI:** Mobile-friendly centered card, dark/light mode via `prefers-color-scheme`, inline validation, loading spinner, 45-second timeout with an 8-second Render cold-start hint, copy-to-clipboard, and keyboard support.

---

## Tech Stack

- **Frontend:** Single-file Glass Iris chat dashboard (`frontend/index.html`) built with plain HTML, CSS (`--u` fluid 1440×1008 scaling, Inter Tight, living glass orb), and vanilla JS (Web Animations API timeline, zero build step), deployed on Vercel
- **Backend:** Python 3.11+ with FastAPI, Uvicorn, Pydantic v2, `python-dotenv`, deployed on Render
- **Web Scraping:** `httpx` + `beautifulsoup4` + `lxml`
- **AI Inference:** Official `groq` Python SDK (`llama-3.3-70b-versatile` — verified active production model in GroqCloud documentation; optional `NVIDIA_API_KEY` fallback via NVIDIA NIM)

---

## Prerequisites

- **Python 3.11+** ([python.org](https://www.python.org/downloads/))
- **Node.js 18+** and **npm** ([nodejs.org](https://nodejs.org/))
- **Free Groq API Key:** Create one at [https://console.groq.com/keys](https://console.groq.com/keys) (no credit card required for the free tier)
  - *Optional alternative:* An NVIDIA NIM API key from [https://build.nvidia.com/](https://build.nvidia.com/) if you set `NVIDIA_API_KEY` instead of `GROQ_API_KEY`.

---

## Local Setup

### 1. Backend Setup

Move into the `backend` folder:

```bash
cd backend
```

Create and activate a virtual environment:

- **macOS / Linux:**
  ```bash
  python3 -m venv venv
  source venv/bin/activate
  ```
- **Windows (Command Prompt):**
  ```cmd
  python -m venv venv
  venv\Scripts\activate
  ```
- **Windows (PowerShell):**
  ```powershell
  python -m venv venv
  venv\Scripts\Activate.ps1
  ```

Install Python dependencies:

```bash
pip install -r requirements.txt
```

Create your environment file from `.env.example`:

- **macOS / Linux:**
  ```bash
  cp .env.example .env
  ```
- **Windows (Command Prompt):**
  ```cmd
  copy .env.example .env
  ```

**Important — Exact `.env` location:**  
Your backend environment file MUST be saved at **`backend/.env`** (inside the `backend/` directory, right next to `main.py`).

Open `backend/.env` and set your variables:

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `GROQ_API_KEY` | Yes (unless using `NVIDIA_API_KEY`) | — | Your free API key from `https://console.groq.com/keys`. Never commit this file. |
| `GROQ_MODEL` | No | `llama-3.3-70b-versatile` | Non-deprecated Groq production model ID (`https://console.groq.com/docs/models`). |
| `NVIDIA_API_KEY` | No | — | Optional fallback key for NVIDIA NIM (`integrate.api.nvidia.com`) used only if `GROQ_API_KEY` is unset. |
| `NVIDIA_MODEL` | No | `nvidia/nemotron-3.5-bolt-e4b` | Model ID used when `NVIDIA_API_KEY` is active. |
| `ALLOWED_ORIGINS` | No | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated list of frontend origins permitted by CORS. |

Start the FastAPI development server:

```bash
uvicorn main:app --reload --port 8000
```

Verify the backend health endpoint at [http://localhost:8000/health](http://localhost:8000/health) (`{"status":"ok"}`).

---

### 2. Frontend Setup

The frontend is a zero-build single-file app (`frontend/index.html`). Open `frontend/index.html` with any static server, for example:

```bash
cd frontend
python3 -m http.server 5173
```

Open [http://localhost:5173](http://localhost:5173) in your browser. When running on `localhost` or `127.0.0.1`, the UI automatically targets `http://localhost:8000` (and defaults to the live Render backend URL when deployed).

---

## API Documentation

### `GET /health`

Health check endpoint used by Render.

**Response (`200 OK`):**

```json
{
  "status": "ok"
}
```

### `POST /api/summarize`

Scrapes a public webpage URL and returns an AI-generated summary.

**Sample `curl` Request:**

```bash
curl -X POST http://localhost:8000/api/summarize \
  -H "Content-Type: application/json" \
  -d '{"url": "https://en.wikipedia.org/wiki/FastAPI"}'
```

**Success Response (`200 OK`):**

```json
{
  "url": "https://en.wikipedia.org/wiki/FastAPI",
  "title": "FastAPI - Wikipedia",
  "summary": "FastAPI is a modern Python web framework for building APIs using standard type hints...\n\n- Built on Starlette and Pydantic\n- Generates automatic OpenAPI documentation\n- Supports async request handling",
  "word_count": 721
}
```

**Error Responses (all errors return `{ "detail": "message" }`):**

| Status | Cause | Example Response |
| --- | --- | --- |
| `400 Bad Request` | Invalid URL scheme/format, URL > 2048 chars, or SSRF-blocked host/IP | `{"detail": "Access to localhost or internal hostnames is not allowed."}` |
| `422 Unprocessable Entity` | Missing/invalid JSON fields, non-HTML content type, > 2 MB response, or < 200 chars of readable text | `{"detail": "Page has little readable text, it may require JavaScript or block bots"}` |
| `429 Too Many Requests` | Exceeded 10 requests/minute per IP or upstream AI rate limit | `{"detail": "Rate limit exceeded (10 requests/minute). Please wait before trying again."}` |
| `502 Bad Gateway` | Target website returned HTTP 4xx/5xx, DNS lookup failed, redirect limit exceeded, or AI service connection error | `{"detail": "Target page blocked automated access or requires login (HTTP 403)."}` |
| `504 Gateway Timeout` | Upstream AI inference timed out | `{"detail": "AI summarization timed out. Please try again."}` |
| `500 Internal Server Error` | Invalid server API credentials or unexpected unhandled error | `{"detail": "An unexpected server error occurred. Please try again later."}` |

---

## Deployment Guide (Render + Vercel)

Follow this exact deployment order so CORS works on the first request:

1. **Deploy the Backend on Render first**
2. **Deploy the Frontend on Vercel second** (pointing `VITE_API_URL` to the Render URL)
3. **Update `ALLOWED_ORIGINS` on Render** to your live Vercel URL

### Step 1: Deploy Backend on Render (Free Web Service)

1. Push this repository to a **public GitHub repository**.
2. In the [Render Dashboard](https://dashboard.render.com/), click **New +** -> **Web Service**, and connect your GitHub repository.
3. Configure these settings:
   - **Root Directory:** `backend`
   - **Runtime:** `Python 3`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Instance Type:** `Free`
   - **Health Check Path:** `/health`
4. Add Environment Variables on Render:
   - `GROQ_API_KEY` = your Groq API key
   - `GROQ_MODEL` = `llama-3.3-70b-versatile`
   - `ALLOWED_ORIGINS` = `http://localhost:5173` *(you will update this in Step 3)*
5. Click **Create Web Service** and copy your live Render URL (e.g. `https://ai-web-summarizer-api.onrender.com`).

### Step 2: Deploy Frontend on Vercel

1. In the [Vercel Dashboard](https://vercel.com/new), import the same GitHub repository.
2. Configure these settings:
   - **Root Directory:** `frontend`
   - **Framework Preset:** `Vite`
   - **Build Command:** `npm run build`
   - **Output Directory:** `dist`
3. Add Environment Variable:
   - `VITE_API_URL` = your Render backend URL from Step 1 (e.g. `https://ai-web-summarizer-api.onrender.com` — **no trailing slash**)
4. Click **Deploy** and copy your live Vercel URL (e.g. `https://ai-web-summarizer.vercel.app`).

### Step 3: Update CORS on Render

1. Return to your Render Web Service -> **Environment**.
2. Update `ALLOWED_ORIGINS` to your exact Vercel URL (or comma-separated Vercel + local dev URLs, never `*`):
   ```text
   https://ai-web-summarizer.vercel.app
   ```
3. Save changes so Render restarts with the updated CORS allowlist.

---

## Project Structure

```text
ai-web-summarizer/
├── backend/
│   ├── main.py              # FastAPI app, CORS, rate limiter, startup key check, error handlers
│   ├── scraper.py           # URL validation, SSRF protection, httpx streaming, BeautifulSoup extraction
│   ├── summarizer.py        # Groq SDK integration (+ optional NVIDIA NIM fallback)
│   ├── requirements.txt     # Pinned Python dependencies
│   ├── .env.example         # Backend environment variable template
│   └── render.yaml          # Render service configuration reference
├── frontend/
│   ├── index.html           # Single-file Glass Iris dashboard (HTML, CSS, vanilla JS, inline orb)
│   └── vercel.json          # Zero-build static deployment config for Vercel
├── docs/
│   ├── architecture.svg     # Animated 7-component architecture diagram banner
│   └── demo.gif             # Recorded Glass Iris UI + FastAPI + SSRF demo walkthrough
├── architecture.html        # Interactive flow explorer (Prod & Local Dev modes)
├── architecture.md          # Component & flow architecture documentation
├── .gitignore               # Ignores .env, venv, node_modules, dist, __pycache__
└── README.md
```

---

## Security Notes

- **SSRF Protection:** Every submitted URL and redirect destination (`max 5` redirects) is parsed, restricted to `http`/`https`, resolved via DNS, and checked against loopback (`127.0.0.0/8`, `::1`), private (`10/8`, `172.16/12`, `192.168/16`, `fc00::/7`), link-local (`169.254/16`, `fe80::/10`), multicast, and reserved ranges before any content is downloaded.
- **Rate Limiting:** The `/api/summarize` endpoint limits callers to 10 requests per minute per IP in memory to protect free-tier AI quotas.
- **Secrets Management:** API keys are read strictly from environment variables (`backend/.env` locally or Render/Vercel dashboard secrets in production). `.gitignore` excludes all `.env` files, and logs never print keys or authorization headers.
- **Strict CORS:** Wildcard `*` origins are rejected; only explicitly configured origins in `ALLOWED_ORIGINS` are permitted.

---

## Known Limitations

- **JavaScript-Rendered SPAs:** Because scraping uses `httpx` + BeautifulSoup without a headless browser, pages that render all content client-side via JavaScript will return the `"Page has little readable text..."` error.
- **Bot-Protected Sites:** Sites behind aggressive Cloudflare challenges, CAPTCHAs, or login walls may return HTTP 403/429.
- **Render Free-Tier Cold Starts:** Render's free web service spins down after 15 minutes of inactivity. The first request after idle can take 30–50 seconds; the UI handles this with a 45-second timeout and a friendly wakeup message after 8 seconds.
- **In-Memory Rate Limiter:** Rate-limit counters reset if the Render instance restarts and are per-process.

---

## Possible Future Improvements

- Add optional Playwright/headless rendering fallback for JavaScript-heavy sites.
- Cache recent URL summaries in Redis or SQLite with a short TTL to save AI quota on repeat requests.
- Stream tokens via Server-Sent Events (SSE) so summaries appear progressively.
- Add summary length/format toggles (e.g., executive brief, technical bullets, ELI5).
