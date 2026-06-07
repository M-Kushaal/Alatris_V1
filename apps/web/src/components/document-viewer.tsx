"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileText,
  Search,
  Table as TableIcon,
  X,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { getItemContent, itemRawUrl, type ItemContent } from "@/lib/api";

type ViewMode = "overview" | "original";

type HighlightCtx = {
  counter: number;
  active: number;
};

/** Split `text` around case-insensitive matches of `query`, wrapping each in a
 *  <mark>. Match indices are allocated globally (across the whole document, in
 *  render order) via the shared ctx so prev/next can address them; the active
 *  one is tagged so an effect can scroll it into view without refs. */
function highlight(text: string, query: string, ctx: HighlightCtx): ReactNode {
  if (!query) {
    return text;
  }
  const out: ReactNode[] = [];
  const haystack = text.toLowerCase();
  const needle = query.toLowerCase();
  let pos = 0;
  let found = haystack.indexOf(needle, pos);
  while (found !== -1) {
    if (found > pos) {
      out.push(text.slice(pos, found));
    }
    const index = ctx.counter++;
    const isActive = index === ctx.active;
    out.push(
      <mark
        key={`m-${index}`}
        data-active-match={isActive ? "true" : undefined}
        className={cn(
          "rounded-sm",
          isActive ? "bg-brand-orange text-white" : "bg-brand-orange/25 text-foreground"
        )}
      >
        {text.slice(found, found + needle.length)}
      </mark>
    );
    pos = found + needle.length;
    found = haystack.indexOf(needle, pos);
  }
  if (pos < text.length) {
    out.push(text.slice(pos));
  }
  return out;
}

type TableRow = { header: string } | { cells: string[] };

function parseTable(text: string): { rows: TableRow[]; columns: number } {
  const rows: TableRow[] = [];
  let columns = 1;
  for (const line of text.split("\n")) {
    if (line.startsWith("# ")) {
      rows.push({ header: line.slice(2) });
    } else if (line.trim() !== "") {
      const cells = line.split("\t");
      columns = Math.max(columns, cells.length);
      rows.push({ cells });
    }
  }
  return { rows, columns };
}

/** Render the document body synchronously (NOT a component) so the shared
 *  `ctx.counter` is fully incremented by the time the caller reads the match
 *  total for the toolbar. */
function renderBody(content: ItemContent, query: string, ctx: HighlightCtx): ReactNode {
  // Spreadsheet-style data (tab-delimited, e.g. xlsx) → render a real table.
  if (content.content_text.includes("\t")) {
    const { rows, columns } = parseTable(content.content_text);
    return (
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <tbody>
            {rows.map((row, rowIndex) =>
              "header" in row ? (
                <tr key={rowIndex}>
                  <td
                    colSpan={columns}
                    className="border-b border-border bg-secondary/60 px-3 py-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground"
                  >
                    {highlight(row.header, query, ctx)}
                  </td>
                </tr>
              ) : (
                <tr key={rowIndex} className="even:bg-secondary/30">
                  {row.cells.map((cell, cellIndex) => (
                    <td
                      key={cellIndex}
                      className="border-b border-border px-3 py-1.5 text-foreground"
                    >
                      {highlight(cell, query, ctx)}
                    </td>
                  ))}
                </tr>
              )
            )}
          </tbody>
        </table>
      </div>
    );
  }

  // Document-style prose → render chunks with their heading trail, so the
  // overview reads like the source document.
  if (content.chunks.length > 0) {
    return (
      <div className="flex flex-col gap-4">
        {content.chunks.map((chunk) => (
          <div key={chunk.id} className="flex flex-col gap-1">
            {chunk.section_path ? (
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {highlight(chunk.section_path, query, ctx)}
              </p>
            ) : null}
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-foreground">
              {highlight(chunk.text, query, ctx)}
            </p>
          </div>
        ))}
      </div>
    );
  }

  // Fallback: raw extracted text split into paragraphs.
  return (
    <div className="flex flex-col gap-3">
      {content.content_text.split(/\n\n+/).map((para, index) => (
        <p
          key={index}
          className="whitespace-pre-wrap text-sm leading-relaxed text-foreground"
        >
          {highlight(para, query, ctx)}
        </p>
      ))}
    </div>
  );
}

export function DocumentViewer({ itemId }: { itemId: string }) {
  const [mode, setMode] = useState<ViewMode>("overview");
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const scrollRef = useRef<HTMLDivElement>(null);

  const { data: content, isLoading } = useQuery({
    queryKey: ["item-content", itemId],
    queryFn: () => getItemContent(itemId),
  });

  function search(next: string) {
    setQuery(next);
    setActive(0); // a changed query invalidates the current match position
  }

  const trimmed = query.trim();

  // Build the body first (synchronously) so the match counter is final before we
  // render the toolbar that reports "n / m".
  const ctx: HighlightCtx = { counter: 0, active };
  const body = content ? renderBody(content, trimmed, ctx) : null;
  const total = ctx.counter;

  // Scroll the active match into view (found by data attribute — no marks ref).
  useEffect(() => {
    if (!trimmed || total === 0) return;
    const node = scrollRef.current?.querySelector<HTMLElement>('[data-active-match="true"]');
    node?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [active, trimmed, total, mode]);

  function step(delta: number) {
    if (total === 0) return;
    setActive((current) => (current + delta + total) % total);
  }

  return (
    <div className="flex flex-col gap-2">
      {/* Toolbar: view toggle + in-document search (the Ctrl-F replacement). */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex rounded-lg border border-border bg-card p-0.5">
          <button
            type="button"
            onClick={() => setMode("overview")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
              mode === "overview"
                ? "bg-secondary text-foreground"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            <FileText className="h-3.5 w-3.5" /> Overview
          </button>
          <button
            type="button"
            onClick={() => setMode("original")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
              mode === "original"
                ? "bg-secondary text-foreground"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            <TableIcon className="h-3.5 w-3.5" /> Original
          </button>
        </div>

        {mode === "overview" ? (
          <div className="flex items-center gap-1.5">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={query}
                onChange={(event) => search(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    step(event.shiftKey ? -1 : 1);
                  }
                }}
                placeholder="Search this document…"
                className="h-8 w-48 pl-7 pr-7 text-sm"
              />
              {query ? (
                <button
                  type="button"
                  onClick={() => search("")}
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              ) : null}
            </div>
            {trimmed ? (
              <>
                <span className="min-w-[3.5rem] text-center text-xs tabular-nums text-muted-foreground">
                  {total === 0 ? "0 / 0" : `${active + 1} / ${total}`}
                </span>
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  className="h-8 w-8"
                  disabled={total === 0}
                  onClick={() => step(-1)}
                >
                  <ChevronUp className="h-4 w-4" />
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  className="h-8 w-8"
                  disabled={total === 0}
                  onClick={() => step(1)}
                >
                  <ChevronDown className="h-4 w-4" />
                </Button>
              </>
            ) : null}
          </div>
        ) : (
          <a
            href={itemRawUrl(itemId)}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-xs text-brand-purple hover:underline"
          >
            Open raw <ExternalLink className="h-3 w-3" />
          </a>
        )}
      </div>

      {mode === "original" ? (
        <iframe
          title="Source file"
          src={itemRawUrl(itemId)}
          className="h-80 w-full rounded-lg border border-border bg-white"
        />
      ) : (
        <div
          ref={scrollRef}
          className="max-h-80 overflow-y-auto rounded-lg border border-border bg-secondary/30 p-3"
        >
          {isLoading ? (
            <p className="text-sm text-muted-foreground">Loading…</p>
          ) : !content || content.content_text.trim() === "" ? (
            <p className="text-sm text-muted-foreground">
              No processed text yet — this item may still be processing or failed.
            </p>
          ) : (
            body
          )}
        </div>
      )}
    </div>
  );
}
