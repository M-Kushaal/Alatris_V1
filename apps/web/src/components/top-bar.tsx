export function TopBar({ title }: { title?: string }) {
  return (
    <header className="flex h-16 items-center justify-between border-b border-border bg-background px-8">
      <h1 className="text-base font-medium text-foreground">
        {title ?? "Workspace"}
      </h1>
      <div className="flex items-center gap-3">
        <span className="text-sm text-muted-foreground">falconedgeai</span>
        <div
          className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-purple text-xs font-semibold text-white"
          aria-hidden="true"
        >
          F
        </div>
      </div>
    </header>
  );
}
