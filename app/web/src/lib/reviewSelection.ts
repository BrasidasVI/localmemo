/** Offsets for the review dialog: selections in the comparison, and the server's positions. No DOM or React
 * imports, so it can be tested with `node --test`. */

/** A redacted piece: [start, end, placeholder]. */
export type Span = [number, number, string];

/** The server counts characters (code points); JavaScript counts UTF-16 units, where an emoji is two.
 * Returns the function that turns the server's offsets in `text` into JavaScript's. */
export function toUtf16(text: string): (offset: number) => number {
  const wide: number[] = []; // the server's offset of each character that takes two units
  let points = 0;
  for (let i = 0; i < text.length; i++, points++) {
    const c = text.charCodeAt(i);
    if (c >= 0xd800 && c <= 0xdbff) {
      const d = text.charCodeAt(i + 1);
      if (d >= 0xdc00 && d <= 0xdfff) {
        wide.push(points);
        i++;
      }
    }
  }
  if (wide.length === 0) return (offset) => offset;
  return (offset) => {
    let lo = 0;
    let hi = wide.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (wide[mid] < offset) lo = mid + 1;
      else hi = mid;
    }
    return offset + lo;
  };
}

/** The parts of a DOM node that cellOffset needs. */
export interface TextNodeLike {
  nodeType: number;
  textContent: string | null;
  childNodes: ArrayLike<TextNodeLike>;
}

/** Characters of `cell` before the DOM position (node, offset), or null when the position is not in the cell.
 * `length` is the length of the cell's line: the space drawn for an empty line does not count. */
export function cellOffset(cell: TextNodeLike, node: TextNodeLike, offset: number, length: number): number | null {
  let count = 0;
  const walk = (at: TextNodeLike): boolean => {
    if (at === node) {
      if (at.nodeType === 3) count += offset;
      else for (let i = 0; i < offset && i < at.childNodes.length; i++) count += (at.childNodes[i].textContent ?? "").length;
      return true;
    }
    if (at.nodeType === 3) {
      count += (at.textContent ?? "").length;
      return false;
    }
    for (let i = 0; i < at.childNodes.length; i++) if (walk(at.childNodes[i])) return true;
    return false;
  };
  return walk(cell) ? Math.min(count, length) : null;
}

/** A range of the redacted text as a range of the original. An end that touches a placeholder takes in all of what
 * it stands for. `left` and `right` are the same pieces in both texts, in order. */
export function rightToOriginal(a: number, b: number, left: Span[], right: Span[]): [number, number] {
  let start: number | null = null;
  let end: number | null = null;
  let shift = 0; // original position minus redacted position
  for (let i = 0; i < right.length; i++) {
    const [r0, r1] = right[i];
    const [o0, o1] = left[i];
    if (start === null && a < r1) start = a >= r0 ? o0 : a + shift;
    if (end === null && b <= r1) end = b > r0 ? o1 : b + shift;
    shift = o1 - r1;
  }
  return [start ?? a + shift, end ?? b + shift];
}

/** What to redact for a selection from a to b in one pane, or null when there is nothing to do: it is empty, too
 * short or long, or already redacted. */
export function selectedText(
  side: "o" | "r",
  a: number,
  b: number,
  original: string,
  left: Span[],
  right: Span[]
): string | null {
  if (a >= b) return null;
  if (side === "r" && right.some(([s, e]) => s <= a && b <= e)) return null;
  let [start, end] = side === "r" ? rightToOriginal(a, b, left, right) : [a, b];
  while (start < end && /\s/.test(original[start])) start++;
  while (end > start && /\s/.test(original[end - 1])) end--;
  if (left.some(([s, e]) => s <= start && end <= e)) return null;
  const text = original.slice(start, end);
  return exactTextOk(text) ? text : null;
}

/** The server's rule for an exact redaction: 2 to 5,000 characters, with a letter or a digit. */
export function exactTextOk(text: string): boolean {
  const t = text.trim();
  if (t.length < 2 || !/[\p{L}\p{N}]/u.test(t)) return false;
  const n = t.length > 5000 ? [...t].length : t.length;
  return n <= 5000;
}
