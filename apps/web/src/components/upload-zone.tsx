"use client";

import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ClassificationConfirmDialog } from "@/components/classification-confirm-dialog";
import { cn } from "@/lib/utils";
import { uploadItemWithProgress, type ItemOut } from "@/lib/api";

// Mirrors the server-side caps so we can reject early with a clear message.
const MAX_FILES = 50;
const MAX_BYTES = 25 * 1024 * 1024;

type UploadState = {
  id: string;
  name: string;
  pct: number;
  status: "uploading" | "done" | "error";
  error?: string;
};

export function UploadZone({ dealId }: { dealId: string }) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [uploads, setUploads] = useState<UploadState[]>([]);
  const [confirmItems, setConfirmItems] = useState<ItemOut[]>([]);
  const [confirmOpen, setConfirmOpen] = useState(false);

  function update(id: string, partial: Partial<UploadState>) {
    setUploads((prev) =>
      prev.map((upload) => (upload.id === id ? { ...upload, ...partial } : upload))
    );
  }

  async function handleFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) {
      return;
    }
    const files = Array.from(fileList);
    if (files.length > MAX_FILES) {
      setUploads([
        {
          id: "batch-error",
          name: `${files.length} files`,
          pct: 0,
          status: "error",
          error: `At most ${MAX_FILES} files per batch.`,
        },
      ]);
      return;
    }

    // Seed a progress row per file so they appear instantly.
    const seeded: UploadState[] = files.map((file, index) => ({
      id: `${Date.now()}-${index}-${file.name}`,
      name: file.name,
      pct: 0,
      status: "uploading",
    }));
    setUploads(seeded);

    const uploaded: ItemOut[] = [];
    await Promise.all(
      files.map(async (file, index) => {
        const row = seeded[index];
        if (file.size > MAX_BYTES) {
          update(row.id, { status: "error", error: "Exceeds 25 MB limit." });
          return;
        }
        try {
          const items = await uploadItemWithProgress(dealId, file, (fraction) =>
            update(row.id, { pct: Math.round(fraction * 100) })
          );
          uploaded.push(...items);
          update(row.id, { status: "done", pct: 100 });
          // Show new rows as soon as each file lands.
          void queryClient.invalidateQueries({ queryKey: ["items", dealId] });
        } catch (error) {
          update(row.id, {
            status: "error",
            error: error instanceof Error ? error.message : "Upload failed.",
          });
        }
      })
    );

    void queryClient.invalidateQueries({ queryKey: ["deal", dealId] });

    // Prompt for confirmation on anything the classifier was unsure about.
    if (uploaded.some((item) => item.classification_uncertain)) {
      setConfirmItems(uploaded);
      setConfirmOpen(true);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          void handleFiles(event.dataTransfer.files);
        }}
        className={cn(
          "flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed p-8 text-center transition-colors",
          dragging
            ? "border-brand-purple bg-brand-purple/5"
            : "border-border bg-card"
        )}
      >
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-secondary text-brand-purple">
          <Upload className="h-5 w-5" aria-hidden="true" />
        </div>
        <div>
          <p className="text-sm font-medium text-foreground">
            Drag & drop files to ingest
          </p>
          <p className="text-sm text-muted-foreground">
            Emails, term sheets, transcripts, and documents — single or bulk.
          </p>
        </div>
        <input
          ref={inputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(event) => {
            void handleFiles(event.target.files);
            event.target.value = "";
          }}
        />
        <Button
          type="button"
          variant="outline"
          onClick={() => inputRef.current?.click()}
        >
          Choose files
        </Button>
      </div>

      {uploads.length > 0 ? (
        <div className="flex flex-col gap-2 rounded-xl border border-border bg-card p-3">
          {uploads.map((upload) => (
            <div key={upload.id} className="flex flex-col gap-1">
              <div className="flex items-center justify-between text-xs">
                <span className="flex items-center gap-1.5 truncate text-foreground">
                  {upload.status === "done" ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-status-ready" />
                  ) : upload.status === "error" ? (
                    <AlertCircle className="h-3.5 w-3.5 text-status-failed" />
                  ) : null}
                  <span className="truncate">{upload.name}</span>
                </span>
                <span
                  className={cn(
                    "tabular-nums",
                    upload.status === "error"
                      ? "text-status-failed"
                      : "text-muted-foreground"
                  )}
                >
                  {upload.status === "error"
                    ? (upload.error ?? "Failed")
                    : upload.status === "done"
                      ? "Done"
                      : `${upload.pct}%`}
                </span>
              </div>
              {upload.status !== "error" ? (
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-secondary">
                  <div
                    className={cn(
                      "h-full rounded-full transition-all",
                      upload.status === "done"
                        ? "bg-status-ready"
                        : "bg-brand-purple"
                    )}
                    style={{ width: `${upload.pct}%` }}
                  />
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}

      <ClassificationConfirmDialog
        key={confirmItems.map((item) => item.id).join(",")}
        items={confirmItems}
        dealId={dealId}
        open={confirmOpen}
        onOpenChange={setConfirmOpen}
      />
    </div>
  );
}
