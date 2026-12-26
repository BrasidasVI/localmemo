import * as React from "react";
import Markdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import type { Components } from "react-markdown";
import { enhanceChildrenWithCitations } from "@/lib/citations";
import { parseSrcLink } from "@/lib/hash-route";
import type { DocId, OpenSource } from "@/lib/types";
import { cn } from "@/lib/utils";

interface LegalMarkdownProps {
  content: string;
  doc?: DocId;
  onOpenSource: OpenSource;
  /** The map this text's line numbers belong to (client matters). */
  mapHash?: string;
  className?: string;
}

/** Scrolls to a numbered provision under the same chain heading as the link ("#provision=4"). */
function goToProvision(link: HTMLElement, n: string) {
  const headings = [...(link.closest(".chat-prose")?.querySelectorAll<HTMLElement>("h2,h3,h4,h5,h6") ?? [])];
  const numbered = (h: HTMLElement) => /^\d+\. /.test(h.textContent ?? "");
  const before = headings.filter((h) => h.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING);
  const chain = before.findLastIndex((h) => !numbered(h));
  const target = headings.slice(chain + 1).find((h) => h.textContent?.startsWith(`${n}. `));
  if (!target) return;
  target.tabIndex = -1;
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: "start", behavior: "smooth" });
}

export function LegalMarkdown({
  content,
  doc,
  onOpenSource,
  mapHash,
  className,
}: LegalMarkdownProps) {
  const components = React.useMemo<Components>(() => {
    const wrap =
      <T extends keyof React.JSX.IntrinsicElements>(Tag: T, keyPrefix: string) =>
      ({ children, ...props }: React.ComponentPropsWithoutRef<T>) => {
        const enhanced = enhanceChildrenWithCitations(
          children,
          doc,
          onOpenSource,
          keyPrefix
        );
        return React.createElement(Tag, props, enhanced);
      };

    return {
      a: ({ href, children, node: _node, ...props }) => {
        const provision = href?.match(/^#provision=(\d+)$/)?.[1];
        const source = href?.startsWith("#src=") ? parseSrcLink(href) : null;
        if (source) {
          return (
            <a
              {...props}
              href={href}
              onClick={(e) => {
                e.preventDefault();                 // the page address is the app's route
                onOpenSource(source.src, source.lines, mapHash, source.cols);
              }}
            >
              {children}
            </a>
          );
        }
        return (
          <a
            {...props}
            href={href}
            onClick={
              provision
                ? (e) => {
                    e.preventDefault();             // the page address is the app's route
                    goToProvision(e.currentTarget, provision);
                  }
                : undefined
            }
          >
            {children}
          </a>
        );
      },
      p: wrap("p", "p"),
      li: wrap("li", "li"),
      td: wrap("td", "td"),
      th: wrap("th", "th"),
      blockquote: wrap("blockquote", "bq"),
      h1: wrap("h1", "h1"),
      h2: wrap("h2", "h2"),
      h3: wrap("h3", "h3"),
      h4: wrap("h4", "h4"),
      h5: wrap("h5", "h5"),
      h6: wrap("h6", "h6"),
    };
  }, [doc, onOpenSource, mapHash]);

  return (
    <div className={cn("chat-prose", className)}>
      <Markdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeSanitize]}
        components={components}
      >
        {content}
      </Markdown>
    </div>
  );
}
