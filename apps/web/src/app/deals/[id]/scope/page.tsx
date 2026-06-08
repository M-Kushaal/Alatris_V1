"use client";

import { use, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Check, Mailbox, ShieldCheck, Users, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  acceptScopeSuggestion,
  getScopeScreen,
  rejectScopeSuggestion,
  updateParticipantPolicy,
  type ScopePolicy,
} from "@/lib/api";
import { cn } from "@/lib/utils";

function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleString();
}

export default function ScopePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const queryClient = useQueryClient();
  const [actionFilter, setActionFilter] = useState<string>("all");

  const { data, isLoading } = useQuery({
    queryKey: ["scope", id],
    queryFn: () => getScopeScreen(id),
  });
  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["scope", id] });

  const setPolicy = useMutation({
    mutationFn: ({ pid, policy }: { pid: string; policy: ScopePolicy }) =>
      updateParticipantPolicy(pid, policy),
    onSuccess: invalidate,
  });
  const accept = useMutation({ mutationFn: acceptScopeSuggestion, onSuccess: invalidate });
  const reject = useMutation({ mutationFn: rejectScopeSuggestion, onSuccess: invalidate });

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <Link
        href={`/deals/${id}`}
        className="inline-flex w-fit items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to deal
      </Link>

      <div>
        <h2 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-foreground">
          <ShieldCheck className="h-6 w-6 text-brand-purple" />
          Scope &amp; compliance
        </h2>
        <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
          Nothing enters Alatris unless explicitly flagged — and then only that
          conversation and its recognised participants. Everything below is
          audited.
        </p>
      </div>

      {isLoading || !data ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : (
        <>
          {/* Pending suggestions (preview only, no content) */}
          <section className="flex flex-col gap-3">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
              <Mailbox className="h-4 w-4" /> Pending suggestions ({data.suggestions.length})
            </h3>
            {data.suggestions.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border bg-card p-6 text-center text-sm text-muted-foreground">
                No suggestions. Strays matching this deal show here with a
                metadata preview only — their content is never stored until you
                accept.
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                {data.suggestions.map((s) => (
                  <div
                    key={s.id}
                    className="surface flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant="secondary" className="border-transparent">
                          {s.reason.replace("_", " ")}
                        </Badge>
                        <span className="text-xs text-muted-foreground">
                          {fmtDate(s.preview.date)}
                        </span>
                      </div>
                      <p className="mt-1 truncate text-sm font-medium text-foreground">
                        {s.preview.subject ?? "(no subject)"}
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        from {s.preview.sender ?? "unknown"}
                      </p>
                    </div>
                    <div className="flex shrink-0 gap-2">
                      <Button size="sm" onClick={() => accept.mutate(s.id)} disabled={accept.isPending}>
                        <Check className="h-4 w-4" /> Accept
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => reject.mutate(s.id)}
                        disabled={reject.isPending}
                      >
                        <X className="h-4 w-4" /> Reject
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Subscriptions */}
          <section className="flex flex-col gap-3">
            <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
              Subscribed conversations ({data.subscriptions.length})
            </h3>
            {data.subscriptions.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border bg-card p-6 text-center text-sm text-muted-foreground">
                No conversations subscribed yet. BCC the deal address to capture a
                thread.
              </div>
            ) : (
              <div className="overflow-hidden rounded-xl border border-border bg-card">
                <table className="w-full text-sm">
                  <thead className="bg-secondary/60 text-xs uppercase tracking-wide text-muted-foreground">
                    <tr>
                      <th className="px-3 py-2 text-left">Provider</th>
                      <th className="px-3 py-2 text-left">Mailbox</th>
                      <th className="px-3 py-2 text-left">Subscribed via</th>
                      <th className="px-3 py-2 text-left">When</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.subscriptions.map((sub) => (
                      <tr key={sub.id} className="border-t border-border">
                        <td className="px-3 py-2 capitalize">{sub.provider}</td>
                        <td className="truncate px-3 py-2">{sub.mailbox || "—"}</td>
                        <td className="px-3 py-2">{sub.subscribed_via}</td>
                        <td className="px-3 py-2 text-muted-foreground">
                          {fmtDate(sub.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* Participants with policy toggle */}
          <section className="flex flex-col gap-3">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
              <Users className="h-4 w-4" /> Participants ({data.participants.length})
            </h3>
            {data.participants.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border bg-card p-6 text-center text-sm text-muted-foreground">
                No participants yet.
              </div>
            ) : (
              <div className="flex flex-col gap-1.5">
                {data.participants.map((p) => (
                  <div
                    key={p.id}
                    className="flex items-center justify-between gap-3 rounded-lg border border-border bg-card px-3 py-2"
                  >
                    <span className="truncate text-sm text-foreground">
                      {p.email_address}
                      <span className="ml-2 text-xs text-muted-foreground">
                        ({p.source})
                      </span>
                    </span>
                    <div className="inline-flex rounded-lg border border-border p-0.5">
                      {(["suggest", "auto_ingest"] as ScopePolicy[]).map((policy) => (
                        <button
                          key={policy}
                          type="button"
                          onClick={() => setPolicy.mutate({ pid: p.id, policy })}
                          className={cn(
                            "rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                            p.policy === policy
                              ? "bg-brand-purple text-white"
                              : "text-muted-foreground hover:text-foreground"
                          )}
                        >
                          {policy === "auto_ingest" ? "Auto-ingest" : "Suggest"}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Audit log */}
          <section className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                Audit log
              </h3>
              {data.audit.length > 0 ? (
                <select
                  value={actionFilter}
                  onChange={(e) => setActionFilter(e.target.value)}
                  className="rounded-md border border-border bg-card px-2 py-1 text-xs text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-purple"
                >
                  <option value="all">All actions</option>
                  {Array.from(new Set(data.audit.map((a) => a.action))).map((action) => (
                    <option key={action} value={action}>
                      {action.replace(/_/g, " ")}
                    </option>
                  ))}
                </select>
              ) : null}
            </div>
            {data.audit.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border bg-card p-6 text-center text-sm text-muted-foreground">
                No scope activity yet.
              </div>
            ) : (
              <div className="flex flex-col divide-y divide-border rounded-xl border border-border bg-card">
                {data.audit
                  .filter((entry) => actionFilter === "all" || entry.action === actionFilter)
                  .map((entry) => (
                  <div key={entry.id} className="flex items-center justify-between gap-3 px-3 py-2">
                    <span className="text-sm text-foreground">
                      <span className="font-medium">{entry.actor}</span>{" "}
                      {entry.action.replace(/_/g, " ")}
                    </span>
                    <span className="shrink-0 text-xs text-muted-foreground">
                      {fmtDate(entry.created_at)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
