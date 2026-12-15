import * as React from "react";
import Markdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import type { Components } from "react-markdown";
import { enhanceChildrenWithCitations } from "@/lib/citations";
import type { DocId } from "@/lib/types";
import { cn } from "@/lib/utils";

interface LegalMarkdownProps {
  content: string;
  doc?: DocId;
  onOpenSource: (key: string) => void;
  className?: string;
}

export function LegalMarkdown({
  content,
  doc,
  onOpenSource,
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
  }, [doc, onOpenSource]);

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
