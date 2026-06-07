"use client";

import { use, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Check, GitMerge, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { EntityDrawer, EntityChip } from "@/components/entity-drawer";
import {
  acceptMerge,
  confirmLink,
  getMergeSuggestions,
  getReviewQueue,
  rejectLink,
  rejectMerge,
} from "@/lib/api";
import { cn } from "@/lib/utils";

export default function ReviewPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const queryClient = useQueryClient();
  const [entityId, setEntityId] = useState<string | null>(null);

  const { data: links = [], isLoading: linksLoading } = useQuery({
    queryKey: ["review-queue", id],
    queryFn: () => getReviewQueue(id),
  });
  const { data: merges = [], isLoading: mergesLoading } = useQuery({
    queryKey: ["merge-suggestions"],
    queryFn: getMergeSuggestions,
  });

  const refetchLinks = () =>
    queryClient.invalidateQueries({ queryKey: ["review-queue", id] });
  const refetchMerges = () =>
    queryClient.invalidateQueries({ queryKey: ["merge-suggestions"] });

  const confirm = useMutation({
    mutationFn: confirmLink,
    onSuccess: refetchLinks,
  });
  const reject = useMutation({ mutationFn: rejectLink, onSuccess: refetchLinks });
  const accept = useMutation({ mutationFn: acceptMerge, onSuccess: refetchMerges });
  const rejectM = useMutation({ mutationFn: rejectMerge, onSuccess: refetchMerges });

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
        <h2 className="text-2xl font-semibold tracking-tight text-foreground">
          Review
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Confirm uncertain entity links and resolve possible duplicates. Nothing
          here was applied automatically.
        </p>
      </div>

      {/* Pending links */}
      <section className="flex flex-col gap-3">
        <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
          Pending links ({links.length})
        </h3>
        {linksLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : links.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border bg-card p-8 text-center text-sm text-muted-foreground">
            Nothing to review — all links are confident.
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            {links.map((link) => (
              <div
                key={link.link_id}
                className="surface flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <EntityChip
                      name={link.entity.name}
                      entityType={link.entity.entity_type}
                      onClick={() => setEntityId(link.entity.id)}
                    />
                    <span className="text-xs text-muted-foreground">
                      {link.link_type}
                    </span>
                    <Badge variant="secondary" className="border-transparent">
                      {Math.round(link.confidence * 100)}%
                    </Badge>
                  </div>
                  <p className="mt-1 truncate text-sm text-foreground">
                    {link.item_title ?? "Untitled"}
                  </p>
                  {link.quote_context ? (
                    <p className="mt-0.5 line-clamp-2 text-xs italic text-muted-foreground">
                      “{link.quote_context}”
                    </p>
                  ) : null}
                </div>
                <div className="flex shrink-0 gap-2">
                  <Button
                    size="sm"
                    onClick={() => confirm.mutate(link.link_id)}
                    disabled={confirm.isPending}
                  >
                    <Check className="h-4 w-4" /> Confirm
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => reject.mutate(link.link_id)}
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

      {/* Merge suggestions */}
      <section className="flex flex-col gap-3">
        <h3 className="flex items-center gap-1.5 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
          <GitMerge className="h-4 w-4" /> Possible duplicates ({merges.length})
        </h3>
        {mergesLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : merges.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border bg-card p-8 text-center text-sm text-muted-foreground">
            No duplicate entities suggested.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {merges.map((merge) => (
              <div key={merge.id} className="surface flex flex-col gap-3 p-4">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-muted-foreground">
                    Same entity? · {Math.round(merge.score * 100)}% match
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  {[merge.entity_a, merge.entity_b].map((entity, index) => (
                    <div key={entity.id} className="contents">
                      {index === 1 ? (
                        <span className="text-muted-foreground">↔</span>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => setEntityId(entity.id)}
                        className={cn(
                          "flex-1 truncate rounded-lg border border-border bg-card px-3 py-2 text-left text-sm hover:bg-secondary"
                        )}
                      >
                        <span className="block truncate font-medium text-foreground">
                          {entity.name}
                        </span>
                        <span className="text-xs capitalize text-muted-foreground">
                          {entity.entity_type} · {entity.status}
                        </span>
                      </button>
                    </div>
                  ))}
                </div>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    onClick={() => accept.mutate(merge.id)}
                    disabled={accept.isPending}
                  >
                    <GitMerge className="h-4 w-4" /> Merge
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => rejectM.mutate(merge.id)}
                    disabled={rejectM.isPending}
                  >
                    <X className="h-4 w-4" /> Keep separate
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <EntityDrawer
        entityId={entityId}
        open={entityId !== null}
        onOpenChange={(next) => !next && setEntityId(null)}
      />
    </div>
  );
}
