"use client";

import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { uploadItems } from "@/lib/api";

export function UploadZone({ dealId }: { dealId: string }) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const mutation = useMutation({
    mutationFn: (files: File[]) => uploadItems(dealId, files),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["items", dealId] });
      void queryClient.invalidateQueries({ queryKey: ["deal", dealId] });
    },
  });

  function handleFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) {
      return;
    }
    mutation.mutate(Array.from(fileList));
  }

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        handleFiles(event.dataTransfer.files);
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
          handleFiles(event.target.files);
          event.target.value = "";
        }}
      />
      <Button
        type="button"
        variant="outline"
        onClick={() => inputRef.current?.click()}
        disabled={mutation.isPending}
      >
        {mutation.isPending ? "Uploading…" : "Choose files"}
      </Button>
      {mutation.isError ? (
        <p className="text-sm text-status-failed">
          {mutation.error instanceof Error
            ? mutation.error.message
            : "Upload failed."}
        </p>
      ) : null}
    </div>
  );
}
