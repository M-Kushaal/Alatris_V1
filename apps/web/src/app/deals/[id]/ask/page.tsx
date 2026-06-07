"use client";

import { use } from "react";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";

import { AskChat } from "@/components/ask-chat";

export default function AskPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6">
      <Link
        href={`/deals/${id}`}
        className="inline-flex w-fit items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to deal
      </Link>

      <div>
        <h2 className="text-2xl font-semibold tracking-tight text-foreground">
          Ask
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Plain-language questions, answered with citations from this deal.
        </p>
      </div>

      <AskChat dealId={id} />
    </div>
  );
}
