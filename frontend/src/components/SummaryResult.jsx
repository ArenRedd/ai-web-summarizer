import { useState } from "react";

function parseSummaryBlocks(summaryText) {
  const lines = summaryText
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);

  const paragraphs = [];
  const bullets = [];

  for (const line of lines) {
    const bulletMatch = line.match(/^(?:[-*•]|\d+\.)\s+(.*)$/);
    if (bulletMatch && bulletMatch[1]) {
      bullets.push(bulletMatch[1].trim());
    } else {
      paragraphs.push(line);
    }
  }

  return { paragraphs, bullets };
}

export default function SummaryResult({ result, onReset }) {
  const [copied, setCopied] = useState(false);

  if (!result) {
    return null;
  }

  const { paragraphs, bullets } = parseSummaryBlocks(result.summary);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(result.summary);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback for environments where Clipboard API is restricted.
      const textarea = document.createElement("textarea");
      textarea.value = result.summary;
      textarea.setAttribute("readonly", "");
      textarea.style.position = "absolute";
      textarea.style.left = "-9999px";
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    }
  }

  return (
    <section className="result-card" aria-label="Summary result">
      <div className="result-header">
        <div className="result-title-group">
          <h2 className="result-title">{result.title}</h2>
          <a
            className="result-url"
            href={result.url}
            target="_blank"
            rel="noopener noreferrer"
          >
            {result.url}
          </a>
        </div>
        <span className="word-badge">
          {result.word_count.toLocaleString()} words extracted
        </span>
      </div>

      <div className="result-body">
        {paragraphs.map((paragraph, index) => (
          <p key={`p-${index}`} className="summary-paragraph">
            {paragraph}
          </p>
        ))}

        {bullets.length > 0 && (
          <ul className="summary-bullets">
            {bullets.map((bullet, index) => (
              <li key={`b-${index}`}>{bullet}</li>
            ))}
          </ul>
        )}
      </div>

      <div className="result-actions">
        <button
          type="button"
          className="btn-secondary"
          onClick={handleCopy}
        >
          {copied ? "Copied!" : "Copy summary"}
        </button>
        <button
          type="button"
          className="btn-ghost"
          onClick={onReset}
        >
          Summarize another
        </button>
      </div>
    </section>
  );
}
