import { useEffect, useRef, useState } from "react";
import ErrorBanner from "./components/ErrorBanner.jsx";
import SummaryResult from "./components/SummaryResult.jsx";

const API_BASE_URL = (
  import.meta.env.VITE_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");

const REQUEST_TIMEOUT_MS = 45000;
const COLD_START_HINT_DELAY_MS = 8000;

function validateUrlInput(value) {
  const trimmed = value.trim();
  if (!trimmed) {
    return "Please enter a webpage URL.";
  }
  if (!/^https?:\/\//i.test(trimmed)) {
    return "URL must start with http:// or https://.";
  }
  try {
    const parsed = new URL(trimmed);
    if (!parsed.hostname) {
      return "Please enter a valid URL with a hostname.";
    }
  } catch {
    return "Please enter a valid webpage URL.";
  }
  return "";
}

export default function App() {
  const [url, setUrl] = useState("");
  const [validationError, setValidationError] = useState("");
  const [apiError, setApiError] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [showWakeHint, setShowWakeHint] = useState(false);
  const [result, setResult] = useState(null);

  const inputRef = useRef(null);
  const abortControllerRef = useRef(null);

  useEffect(() => {
    return () => {
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, []);

  function handleUrlChange(event) {
    const nextValue = event.target.value;
    setUrl(nextValue);
    if (validationError) {
      setValidationError("");
    }
    if (apiError) {
      setApiError("");
    }
  }

  function handleReset() {
    setUrl("");
    setValidationError("");
    setApiError("");
    setResult(null);
    window.setTimeout(() => {
      inputRef.current?.focus();
    }, 0);
  }

  async function handleSubmit(event) {
    event.preventDefault();

    const clientError = validateUrlInput(url);
    if (clientError) {
      setValidationError(clientError);
      setApiError("");
      inputRef.current?.focus();
      return;
    }

    setValidationError("");
    setApiError("");
    setResult(null);
    setIsLoading(true);
    setShowWakeHint(false);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    let timedOut = false;
    const timeoutId = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, REQUEST_TIMEOUT_MS);

    const wakeHintId = window.setTimeout(() => {
      setShowWakeHint(true);
    }, COLD_START_HINT_DELAY_MS);

    try {
      const response = await fetch(`${API_BASE_URL}/api/summarize`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ url: url.trim() }),
        signal: controller.signal,
      });

      let data = null;
      try {
        data = await response.json();
      } catch {
        data = null;
      }

      if (!response.ok) {
        const message =
          data && typeof data.detail === "string"
            ? data.detail
            : `Request failed with status ${response.status}.`;
        setApiError(message);
        return;
      }

      setResult(data);
    } catch (error) {
      if (error.name === "AbortError") {
        if (timedOut) {
          setApiError(
            "Request timed out after 45 seconds. The server may still be waking up or the target page took too long to respond."
          );
        }
      } else {
        setApiError(
          "Unable to reach the summarization server. Check your connection and try again."
        );
      }
    } finally {
      window.clearTimeout(timeoutId);
      window.clearTimeout(wakeHintId);
      abortControllerRef.current = null;
      setIsLoading(false);
      setShowWakeHint(false);
    }
  }

  return (
    <main className="page-wrapper">
      <div className="app-card">
        <header className="app-header">
          <h1 className="app-title">AI Web Page Summarizer</h1>
          <p className="app-subtitle">
            Paste any public article or documentation URL to get a concise overview
            and key takeaways.
          </p>
        </header>

        <form className="summarize-form" onSubmit={handleSubmit} noValidate>
          <label htmlFor="webpage-url" className="input-label">
            Webpage URL
          </label>
          <div className="input-row">
            <input
              ref={inputRef}
              id="webpage-url"
              name="url"
              type="url"
              inputMode="url"
              autoComplete="url"
              placeholder="https://example.com/article"
              value={url}
              onChange={handleUrlChange}
              disabled={isLoading}
              aria-invalid={Boolean(validationError)}
              aria-describedby={validationError ? "url-error" : undefined}
              className={`url-input ${validationError ? "url-input-error" : ""}`}
            />
            <button
              type="submit"
              className="btn-primary"
              disabled={isLoading}
            >
              {isLoading ? (
                <span className="btn-loading">
                  <span className="spinner" aria-hidden="true" />
                  <span>Loading...</span>
                </span>
              ) : (
                "Summarize"
              )}
            </button>
          </div>

          {validationError && (
            <p id="url-error" className="inline-error" role="alert">
              {validationError}
            </p>
          )}
        </form>

        <div className="status-region" aria-live="polite">
          {isLoading && showWakeHint && (
            <p className="wake-hint">
              Server may be waking up, please wait...
            </p>
          )}

          <ErrorBanner message={apiError} />
          <SummaryResult result={result} onReset={handleReset} />
        </div>
      </div>
    </main>
  );
}
