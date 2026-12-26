import * as React from "react";
import type { DocId } from "./types";
import { BRACKET_REF, normalizeRefKey } from "./refKeys";

// Unbracketed section numbers in answers, per document.
const BARE_CORPS_REF = /\b(ss? )(\d{2,4}[A-Z]{0,4})(?=[\s(,.;:)\]]|$)/g;
const BARE_FAR_REF = /(?<![\d.])(\d{1,2}\.\d{3,4}(?:-\d{1,4})?)(?=[\s(,.;:)\]]|$)/g;

export function CitationButton({
  refKey,
  label,
  onOpenSource,
}: {
  refKey: string;
  label: string;
  onOpenSource: (key: string) => void;
}) {
  return (
    <button
      type="button"
      data-ref-key={refKey}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onOpenSource(refKey);
      }}
      className="mx-0.5 inline-flex cursor-pointer items-center rounded border border-citation-border bg-citation-subtle px-1.5 py-px font-mono text-[0.8em] font-medium leading-snug text-citation transition-colors hover:bg-citation hover:text-primary-foreground focus-visible:outline-2 focus-visible:outline-ring"
      title={`Open source text for ${refKey}`}
    >
      {label}
    </button>
  );
}

function linkBareRefs(
  text: string,
  doc: DocId | undefined,
  onOpenSource: (key: string) => void,
  keyPrefix: string
): React.ReactNode[] {
  if (!text) return [];
  if (doc !== "corporations_act" && doc !== "far") return [text];

  const regex =
    doc === "far"
      ? new RegExp(BARE_FAR_REF.source, "g")
      : new RegExp(BARE_CORPS_REF.source, "g");

  const nodes: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    if (doc === "far") {
      const ref = match[1];
      nodes.push(
        <CitationButton
          key={`${keyPrefix}-b-${idx++}`}
          refKey={ref}
          label={ref}
          onOpenSource={onOpenSource}
        />
      );
    } else {
      const prefix = match[1];
      const secNum = match[2];
      nodes.push(prefix);
      nodes.push(
        <CitationButton
          key={`${keyPrefix}-b-${idx++}`}
          refKey={`s ${secNum}`}
          label={secNum}
          onOpenSource={onOpenSource}
        />
      );
    }
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

export function linkCitationsInText(
  text: string,
  doc: DocId | undefined,
  onOpenSource: (key: string) => void,
  keyPrefix = "cit"
): React.ReactNode {
  if (!text || !doc) return text;

  const regex = new RegExp(BRACKET_REF.source, "g");
  const nodes: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      const before = text.slice(lastIndex, match.index);
      nodes.push(...linkBareRefs(before, doc, onOpenSource, `${keyPrefix}-pre-${idx}`));
    }
    const inner = match[1];
    nodes.push(
      <CitationButton
        key={`${keyPrefix}-br-${idx++}`}
        refKey={normalizeRefKey(inner)}
        label={inner}
        onOpenSource={onOpenSource}
      />
    );
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    const tail = text.slice(lastIndex);
    nodes.push(...linkBareRefs(tail, doc, onOpenSource, `${keyPrefix}-tail`));
  }

  return nodes.length === 1 ? nodes[0] : nodes;
}

/**
 * Recursively transforms string children inside React elements (e.g. from react-markdown)
 * into clickable CitationButton nodes, skipping <code> and <pre> blocks.
 */
export function enhanceChildrenWithCitations(
  children: React.ReactNode,
  doc: DocId | undefined,
  onOpenSource: (key: string) => void,
  keyPrefix = "md"
): React.ReactNode {
  return React.Children.map(children, (child, idx) => {
    if (typeof child === "string") {
      return linkCitationsInText(child, doc, onOpenSource, `${keyPrefix}-${idx}`);
    }
    if (React.isValidElement<{ children?: React.ReactNode; href?: string }>(child)) {
      if (child.props.href !== undefined) return child; // no button inside a link
      if (child.type === "code" || child.type === "pre" || child.type === "button") {
        return child;
      }
      if (child.props.children !== undefined) {
        return React.cloneElement(child, {
          children: enhanceChildrenWithCitations(
            child.props.children,
            doc,
            onOpenSource,
            `${keyPrefix}-${idx}`
          ),
        });
      }
    }
    return child;
  });
}
