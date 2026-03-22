/** Capitalize the first letter of a string. */
export function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Human-friendly provider display label from provider ID. */
export function formatProviderName(provider: string): string {
  const normalized = (provider || "").trim().toLowerCase();
  if (normalized === "tesla_personal") return "Tesla";

  return normalized
    .split("_")
    .filter(Boolean)
    .map((part) => capitalize(part))
    .join(" ");
}

/** Parse "YYYYMMDDHHmmss" timestamp from Kia API into a localized time string. */
export function formatSyncTime(raw: string): string {
  if (raw.length !== 14) return raw;
  const iso = `${raw.slice(0, 4)}-${raw.slice(4, 6)}-${raw.slice(6, 8)}T${raw.slice(8, 10)}:${raw.slice(10, 12)}:${raw.slice(12, 14)}`;
  return new Date(iso).toLocaleTimeString();
}
