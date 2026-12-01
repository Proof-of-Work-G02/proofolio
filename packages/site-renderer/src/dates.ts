const MONTH_NAMES = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

const PARTIAL_DATE_PATTERN = /^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$/;

/**
 * Formats a partial date (`YYYY`, `YYYY-MM`, or `YYYY-MM-DD`) deterministically without inventing
 * missing month/day precision or relying on host locale/timezone.
 */
export function formatPartialDate(value: string): string {
  const trimmed = value.trim();
  const match = PARTIAL_DATE_PATTERN.exec(trimmed);
  if (!match) {
    return trimmed;
  }

  const year = match[1];
  const monthRaw = match[2];
  const dayRaw = match[3];
  if (!year) {
    return trimmed;
  }

  if (!monthRaw) {
    return year;
  }

  const monthIndex = Number(monthRaw) - 1;
  const monthName = MONTH_NAMES[monthIndex];
  if (!monthName) {
    return trimmed;
  }

  if (!dayRaw) {
    return `${monthName} ${year}`;
  }

  const day = Number(dayRaw);
  if (!Number.isInteger(day) || day < 1 || day > 31) {
    return trimmed;
  }

  return `${monthName} ${day}, ${year}`;
}

/**
 * Formats a start/end date range. Per Shared Data Contracts §4.2, a missing `endDate` does not
 * imply ongoing employment unless `isCurrent` is explicitly `true`.
 */
export function formatDateRange(
  startDate?: string,
  endDate?: string,
  isCurrent?: boolean,
): string | undefined {
  const start = startDate ? formatPartialDate(startDate) : undefined;
  const end = endDate ? formatPartialDate(endDate) : undefined;

  if (start && end) {
    return `${start} \u2013 ${end}`;
  }
  if (start && isCurrent === true) {
    return `${start} \u2013 Present`;
  }
  if (start) {
    return start;
  }
  if (end) {
    return end;
  }
  return undefined;
}
