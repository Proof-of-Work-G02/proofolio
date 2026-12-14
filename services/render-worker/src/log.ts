import { SERVICE_NAME } from "./config";

type Level = "INFO" | "WARN" | "ERROR";

/**
 * Structured JSON log line (Communication Standards §10.5, §13.1). Never pass draft content,
 * personal data or secrets: only ids, codes and outcomes.
 */
export function log(level: Level, event: string, message: string, fields: object = {}): void {
  const line = JSON.stringify({
    timestamp: new Date().toISOString(),
    level,
    service: SERVICE_NAME,
    event,
    message,
    ...fields,
  });
  if (level === "INFO") console.log(line);
  else console.error(line);
}
