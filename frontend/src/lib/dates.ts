/**
 * Conversions between the API's ISO-8601 datetimes and what the UI shows.
 *
 * `<input type="datetime-local">` speaks "YYYY-MM-DDTHH:mm" in the browser's
 * time zone with no offset, while the API wants an absolute instant.
 */

export function toInputValue(iso: string): string {
  if (!iso) {
    return "";
  }

  const date = new Date(iso);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);

  return local.toISOString().slice(0, 16);
}

export function fromInputValue(value: string): string {
  return value ? new Date(value).toISOString() : "";
}

const dateFormat = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
  year: "numeric",
});
const timeFormat = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });

/** "Sat, Jan 9, 2027 · 8:00 AM – 12:00 PM" */
export function formatRange(start: string, end: string): string {
  const s = new Date(start);
  const e = new Date(end);
  const sameDay = s.toDateString() === e.toDateString();
  const endText = sameDay
    ? timeFormat.format(e)
    : `${dateFormat.format(e)} · ${timeFormat.format(e)}`;

  return `${dateFormat.format(s)} · ${timeFormat.format(s)} – ${endText}`;
}
