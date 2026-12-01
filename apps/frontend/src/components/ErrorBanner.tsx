export interface ErrorBannerProps {
  message: string;
  requestId?: string;
}

export function ErrorBanner({ message, requestId }: ErrorBannerProps) {
  return (
    <section className="error-banner" role="alert">
      <p className="error-banner__message">{message}</p>
      {requestId && (
        <p className="error-banner__request-id">
          Request ID: <code>{requestId}</code>
        </p>
      )}
    </section>
  );
}
