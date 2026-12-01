import { useId, useRef, useState } from "react";

export interface FileDropzoneProps {
  label: string;
  hint?: string;
  error?: string;
  accept?: string;
  disabled?: boolean;
  file?: File | null;
  onFileSelect: (file: File | null) => void;
}

function formatFileSize(size: number) {
  if (size < 1024) return `${size} B`;

  const units = ["KB", "MB", "GB"];
  let value = size / 1024;
  let unitIndex = 0;

  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }

  return `${Number(value.toFixed(1))} ${units[unitIndex]}`;
}

export function FileDropzone({
  label,
  hint,
  error,
  accept,
  disabled = false,
  file,
  onFileSelect,
}: FileDropzoneProps) {
  const generatedId = useId();
  const inputId = `${generatedId}-file`;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  const inputRef = useRef<HTMLInputElement>(null);
  const [internalFile, setInternalFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const selectedFile = file === undefined ? internalFile : file;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ");
  const className = [
    "file-dropzone",
    isDragging && "file-dropzone--dragging",
    disabled && "file-dropzone--disabled",
  ]
    .filter(Boolean)
    .join(" ");

  function selectFile(nextFile: File | null) {
    if (file === undefined) setInternalFile(nextFile);
    onFileSelect(nextFile);
  }

  function handleDrop(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
    if (disabled) return;

    const droppedFile = event.dataTransfer.files[0];
    if (droppedFile) selectFile(droppedFile);
  }

  function removeFile() {
    selectFile(null);
    if (inputRef.current) {
      inputRef.current.value = "";
      inputRef.current.focus();
    }
  }

  return (
    <div
      className={className}
      onDragEnter={() => !disabled && setIsDragging(true)}
      onDragLeave={() => setIsDragging(false)}
      onDragOver={(event) => {
        event.preventDefault();
        if (!disabled) setIsDragging(true);
      }}
      onDrop={handleDrop}
      aria-disabled={disabled || undefined}
    >
      <label className="file-dropzone__label" htmlFor={inputId}>
        {label}
      </label>
      <p className="file-dropzone__prompt">
        {disabled ? "File selection unavailable" : "Choose a file or drop it here"}
      </p>
      <input
        ref={inputRef}
        className="visually-hidden"
        id={inputId}
        type="file"
        accept={accept}
        disabled={disabled}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy || undefined}
        onChange={(event) => selectFile(event.currentTarget.files?.[0] ?? null)}
      />
      {hint && (
        <p className="file-dropzone__hint" id={hintId}>
          {hint}
        </p>
      )}
      {error && (
        <p className="file-dropzone__error" id={errorId}>
          {error}
        </p>
      )}
      {selectedFile && (
        <div className="file-dropzone__file">
          <p className="file-dropzone__file-details">
            <strong>{selectedFile.name}</strong> ({formatFileSize(selectedFile.size)})
          </p>
          <button
            className="button button--secondary"
            type="button"
            onClick={removeFile}
            disabled={disabled}
          >
            Remove file
          </button>
        </div>
      )}
    </div>
  );
}
