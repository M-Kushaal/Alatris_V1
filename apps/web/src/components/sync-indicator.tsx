export function SyncIndicator({ itemCount }: { itemCount: number }) {
  return (
    <div className="inline-flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1.5 text-sm text-muted-foreground">
      <span
        className="h-2 w-2 rounded-full bg-status-ready"
        aria-hidden="true"
      />
      Synced just now · {itemCount} items
    </div>
  );
}
