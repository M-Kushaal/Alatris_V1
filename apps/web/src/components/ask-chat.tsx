"use client";

import { useRef, useState } from "react";
import { Send } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import {
  itemRawUrl,
  streamQuery,
  type Citation,
  type QueryIntent,
} from "@/lib/api";

type ChatMessage = {
  role: "user" | "assistant";
  text: string;
  citations: Citation[];
  intent?: QueryIntent;
};

// The composer embeds [chunk:<id>] markers; hide them and use the chips instead.
function cleanText(text: string): string {
  return text.replace(/\s*\[chunk:[^\]]+\]/g, "").trim();
}

export function AskChat({ dealId }: { dealId: string }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const [source, setSource] = useState<Citation | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  function updateAssistant(fn: (message: ChatMessage) => ChatMessage) {
    setMessages((prev) => {
      const next = [...prev];
      next[next.length - 1] = fn(next[next.length - 1]);
      return next;
    });
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    const question = input.trim();
    if (!question || pending) {
      return;
    }
    setInput("");
    setPending(true);
    setMessages((prev) => [
      ...prev,
      { role: "user", text: question, citations: [] },
      { role: "assistant", text: "", citations: [] },
    ]);

    try {
      await streamQuery(
        dealId,
        { question },
        {
          onIntent: (intent) => updateAssistant((m) => ({ ...m, intent })),
          onToken: (text) =>
            updateAssistant((m) => ({ ...m, text: m.text + text })),
          onCitation: (citation) =>
            updateAssistant((m) => ({
              ...m,
              citations: [...m.citations, citation],
            })),
        }
      );
    } catch (error) {
      updateAssistant((m) => ({
        ...m,
        text:
          m.text ||
          `Sorry — ${error instanceof Error ? error.message : "the query failed."}`,
      }));
    } finally {
      setPending(false);
      requestAnimationFrame(() => {
        scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
      });
    }
  }

  return (
    <div className="flex h-[calc(100vh-12rem)] flex-col gap-4">
      <div
        ref={scrollRef}
        className="surface flex-1 overflow-y-auto p-4"
      >
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-center">
            <p className="text-sm font-medium text-foreground">
              Ask anything about this deal
            </p>
            <p className="max-w-sm text-sm text-muted-foreground">
              Answers cite their sources. Try “What price did each buyer offer?”
              or “Summarize the latest diligence call.”
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {messages.map((message, index) => (
              <div
                key={index}
                className={cn(
                  "flex flex-col gap-2",
                  message.role === "user" ? "items-end" : "items-start"
                )}
              >
                <div
                  className={cn(
                    "max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2 text-sm",
                    message.role === "user"
                      ? "bg-brand-purple text-white"
                      : "bg-secondary text-foreground"
                  )}
                >
                  {message.role === "assistant" && message.text === "" ? (
                    <span className="text-muted-foreground">Thinking…</span>
                  ) : (
                    cleanText(message.text)
                  )}
                </div>
                {message.citations.length > 0 ? (
                  <div className="flex max-w-[85%] flex-wrap gap-1.5">
                    {message.citations.map((citation, cIndex) => (
                      <button
                        key={citation.chunk_id}
                        type="button"
                        onClick={() => setSource(citation)}
                        className="inline-flex items-center gap-1 rounded-full border border-border bg-card px-2 py-0.5 text-xs text-brand-purple hover:bg-secondary"
                      >
                        <span className="font-medium">[{cIndex + 1}]</span>
                        <span className="max-w-[12rem] truncate text-muted-foreground">
                          {citation.label}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </div>

      <form onSubmit={send} className="flex items-center gap-2">
        <Input
          value={input}
          onChange={(event) => setInput(event.target.value)}
          placeholder="Ask a question about this deal…"
          disabled={pending}
        />
        <Button type="submit" disabled={pending || !input.trim()}>
          <Send className="h-4 w-4" />
          {pending ? "Asking…" : "Ask"}
        </Button>
      </form>

      <Dialog open={source !== null} onOpenChange={(next) => !next && setSource(null)}>
        <DialogContent>
          {source ? (
            <>
              <DialogHeader>
                <DialogTitle className="truncate">{source.label}</DialogTitle>
                <DialogDescription>
                  <span className="flex items-center gap-2 pt-1">
                    <Badge
                      variant="secondary"
                      className={cn(
                        "border-transparent",
                        source.data_layer === "primary"
                          ? "bg-status-ready/10 text-status-ready"
                          : "bg-accent text-brand-purple-dark"
                      )}
                    >
                      {source.data_layer}
                    </Badge>
                  </span>
                </DialogDescription>
              </DialogHeader>
              <p className="rounded-lg border border-border bg-secondary/40 p-3 text-sm text-foreground">
                {source.snippet}
              </p>
              <div className="flex justify-end">
                <a
                  href={itemRawUrl(source.item_id)}
                  target="_blank"
                  rel="noreferrer"
                  className="text-sm text-brand-purple hover:underline"
                >
                  Open source file
                </a>
              </div>
            </>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}
