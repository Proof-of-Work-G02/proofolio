import { useEffect, useId, useRef } from "react";

export interface ConfirmDeleteProps {
  name: string;
  /** The site is online now, so deleting it also takes it offline. */
  live: boolean;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** Deleting cannot be undone, so it is confirmed first (HTTP API Contracts §3.8). */
export function ConfirmDelete({ name, live, busy, onConfirm, onCancel }: ConfirmDeleteProps) {
  const titleId = useId();
  const textId = useId();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    cancelRef.current?.focus();
    return () => previous?.focus();
  }, []);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onCancel();
      if (event.key !== "Tab") return;
      // Two buttons: Tab moves between them and never leaves the dialog.
      event.preventDefault();
      const next =
        document.activeElement === cancelRef.current ? confirmRef.current : cancelRef.current;
      next?.focus();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onCancel]);

  return (
    <div className="confirm-delete__backdrop">
      <div
        className="confirm-delete"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={textId}
      >
        <h2 id={titleId}>Delete {name}?</h2>
        <p id={textId}>
          {live ? "The site goes offline and its" : "Its"} content is removed for good. This can't
          be undone.
        </p>
        <div className="confirm-delete__actions">
          <button
            ref={cancelRef}
            type="button"
            className="scene-button scene-button--ghost"
            onClick={onCancel}
          >
            Cancel
          </button>
          <button
            ref={confirmRef}
            type="button"
            className="scene-button confirm-delete__confirm"
            disabled={busy}
            onClick={onConfirm}
          >
            Delete site
          </button>
        </div>
      </div>
    </div>
  );
}
