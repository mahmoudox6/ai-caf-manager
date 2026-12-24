export function formatNumber(
  value: number,
  locale: string,
  options: Intl.NumberFormatOptions = {},
) {
  return new Intl.NumberFormat(locale, {
    ...options,
    numberingSystem: "latn",
  }).format(value);
}

export function formatCurrency(
  value: number,
  currency: string,
  locale: string,
) {
  try {
    return new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
      maximumFractionDigits: 2,
      numberingSystem: "latn",
    }).format(value);
  } catch {
    return `${formatNumber(value, locale, { maximumFractionDigits: 2 })} ${currency}`;
  }
}

export function formatDateTime(value: string, locale: string) {
  const parsed = new Date(value);
  if (!Number.isFinite(parsed.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "short",
    timeStyle: "short",
    numberingSystem: "latn",
  }).format(parsed);
}

export function formatTime(value: string, locale: string) {
  const parsed = new Date(value);
  if (!Number.isFinite(parsed.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
    numberingSystem: "latn",
  }).format(parsed);
}
