export default function ErrorBanner({ message }) {
  if (!message) {
    return null;
  }

  return (
    <div className="error-banner" role="alert" aria-live="assertive">
      <span className="error-icon" aria-hidden="true">
        !
      </span>
      <p className="error-text">{message}</p>
    </div>
  );
}
