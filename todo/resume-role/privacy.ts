const patterns: Array<[string, RegExp]> = [
  ["email", /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/gi],
  ["government ID", /\b\d{3}-\d{2}-\d{4}\b/g],
  [
    "date of birth",
    /\b(?:date of birth|birth date|dob)\s*[:=]\s*(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})/gi,
  ],
  [
    "street address",
    /\b\d{1,6}\s+(?:[A-Za-z0-9.'-]+\s+){0,5}(?:street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|lane|ln|court|ct)\b/gi,
  ],
  [
    "profile URL",
    /https?:\/\/(?:www\.)?(?:linkedin\.com\/in\/[A-Za-z0-9_.-]+\/?|github\.com\/[A-Za-z0-9_.-]+\/?(?![A-Za-z0-9_.-]|\/[A-Za-z0-9_.-]))/gi,
  ],
  ["phone", /(?<!\w)(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}(?!\w)/g],
  [
    "credential",
    /\b(?:password|passwd|secret|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|recovery[_ -]?code)\b\s*[:=]\s*[^\s,;]+/gi,
  ],
  ["bearer token", /\bbearer\s+[A-Za-z0-9._~+/=-]{12,}/gi],
  ["known token", /\b(?:gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}|sk-[A-Za-z0-9_-]{20,})\b/g],
];

export interface RedactionResult {
  text: string;
  counts: Record<string, number>;
}

export function redactText(input: string): RedactionResult {
  let text = input;
  const counts: Record<string, number> = {};
  for (const [label, pattern] of patterns) {
    let count = 0;
    text = text.replace(pattern, () => {
      count += 1;
      return "[REDACTED]";
    });
    if (count > 0) counts[label] = count;
  }
  return { text, counts };
}

export function mergeRedactionCounts(
  ...collections: Array<Record<string, number> | undefined>
): Record<string, number> {
  const merged: Record<string, number> = {};
  for (const collection of collections) {
    for (const [label, count] of Object.entries(collection ?? {})) {
      merged[label] = (merged[label] ?? 0) + count;
    }
  }
  return merged;
}
