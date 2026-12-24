// Pure reference-key helpers (no imports), shared by citations.tsx and tested with node --test.
// Keep normalizeRefKey in step with normalize_ref_key in app/server.py.

// Bracketed references in memos and answers, e.g. [EE:212], [s 254SA], [16.505], [A:736(a)], and a
// client matter's own keys: [D1], [D1:9.1], [D2:Schedule 2].
export const BRACKET_REF =
  /\[((?:D\d+:(?:Schedule|Annexure|Appendix) [A-Z0-9]+|D\d+(?::§?\d+(?:\.\d+)*[A-Za-z]?)?(?=[\s(,;\]|])|[A-Z]{1,3}:L?\d+[A-Za-z0-9.\-]*|s{1,2} \d+[A-Z]{0,4}|\d{1,2}\.\d{3,4}(?:-\d+)?)[^\]]{0,40})\]/g;

const REF_KEY =
  /^(D\d+:(?:Schedule|Annexure|Appendix) [A-Z0-9]+|D\d+(?::§?\d+(?:\.\d+)*[A-Za-z]?)?(?=$|[\s(,;\]])|[A-Z]{1,3}:L?\d+[A-Za-z0-9.\-]*?|s{1,2} \d+[A-Z]{0,4}|\d{1,2}\.\d{3,4}(?:-\d+)?)(?=$|[\s(,;])/;

export function normalizeRefKey(inner: string): string {
  const m = inner.match(REF_KEY);
  if (!m) return inner;
  return m[1].replace(/^ss /, "s ");
}
