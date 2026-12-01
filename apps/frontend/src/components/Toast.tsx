export type ToastVariant = "info" | "success" | "error";

export interface ToastProps {
  message: string;
  variant?: ToastVariant;
  onDismiss?: () => void;
}

export function Toast({ message, variant = "info", onDismiss }: ToastProps) {
  const isError = variant === "error";

  return (
    <div
      className={`toast toast--${variant}`}
      role={isError ? "alert" : "status"}
      aria-live={isError ? "assertive" : "polite"}
    >
      <p className="toast__message">{message}</p>
      {onDismiss && (
        <button className="toast__dismiss" type="button" onClick={onDismiss}>
          Dismiss notification
        </button>
      )}
    </div>
  );
}
