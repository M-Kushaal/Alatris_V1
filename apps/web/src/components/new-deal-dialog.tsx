"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Plus } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { createDeal, type DealOut, type MandateType } from "@/lib/api";

export function NewDealDialog() {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [codename, setCodename] = useState("");
  const [mandateType, setMandateType] = useState<MandateType>("sell_side");
  const [created, setCreated] = useState<DealOut | null>(null);
  const [copied, setCopied] = useState(false);

  const mutation = useMutation({
    mutationFn: () =>
      createDeal({ codename: codename.trim(), mandate_type: mandateType }),
    onSuccess: (deal) => {
      setCreated(deal);
      void queryClient.invalidateQueries({ queryKey: ["deals"] });
    },
  });

  function resetForm() {
    setCodename("");
    setMandateType("sell_side");
    setCreated(null);
    setCopied(false);
    mutation.reset();
  }

  function handleOpenChange(next: boolean) {
    setOpen(next);
    if (!next) {
      resetForm();
    }
  }

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!codename.trim() || mutation.isPending) {
      return;
    }
    mutation.mutate();
  }

  async function handleCopy() {
    if (!created) {
      return;
    }
    try {
      await navigator.clipboard.writeText(created.ingest_address);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger
        render={
          <Button>
            <Plus />
            New deal
          </Button>
        }
      />
      <DialogContent>
        {created ? (
          <div className="flex flex-col gap-4">
            <DialogHeader>
              <DialogTitle>Deal created</DialogTitle>
              <DialogDescription>
                Forward documents and email to this address to start ingesting
                items into <span className="font-medium">{created.codename}</span>.
              </DialogDescription>
            </DialogHeader>
            <div className="flex flex-col gap-1.5">
              <Label>Ingest address</Label>
              <div className="flex items-center gap-2">
                <code className="flex-1 truncate rounded-md border border-border bg-secondary px-3 py-2 text-sm text-brand-purple-dark">
                  {created.ingest_address}
                </code>
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  onClick={handleCopy}
                  aria-label="Copy ingest address"
                >
                  {copied ? (
                    <Check className="text-status-ready" />
                  ) : (
                    <Copy />
                  )}
                </Button>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => handleOpenChange(false)}>
                Done
              </Button>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="flex flex-col gap-4">
            <DialogHeader>
              <DialogTitle>New deal</DialogTitle>
              <DialogDescription>
                Create a deal workspace. An ingest address is generated
                automatically.
              </DialogDescription>
            </DialogHeader>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="codename">Codename</Label>
              <Input
                id="codename"
                value={codename}
                onChange={(event) => setCodename(event.target.value)}
                placeholder="Project Atlas"
                autoFocus
                required
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="mandate-type">Mandate type</Label>
              <Select
                value={mandateType}
                onValueChange={(value) =>
                  setMandateType(value as MandateType)
                }
              >
                <SelectTrigger id="mandate-type" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="sell_side">Sell-side</SelectItem>
                  <SelectItem value="buy_side">Buy-side</SelectItem>
                </SelectContent>
              </Select>
            </div>
            {mutation.isError ? (
              <p className="text-sm text-status-failed">
                {mutation.error instanceof Error
                  ? mutation.error.message
                  : "Failed to create deal."}
              </p>
            ) : null}
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => handleOpenChange(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={mutation.isPending}>
                {mutation.isPending ? "Creating…" : "Create deal"}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
