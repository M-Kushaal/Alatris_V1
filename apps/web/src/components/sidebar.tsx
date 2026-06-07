"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { LayoutGrid, Sparkles } from "lucide-react";

import { cn } from "@/lib/utils";

interface NavItem {
  label: string;
  href: string;
  icon: typeof LayoutGrid;
}

const NAV_ITEMS: NavItem[] = [
  { label: "Deals", href: "/deals", icon: LayoutGrid },
];

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="flex h-screen w-60 flex-col border-r border-sidebar-border bg-sidebar">
      <div className="flex h-16 items-center gap-2 px-5">
        <Link
          href="/deals"
          className="flex items-center gap-2 text-[1.35rem] font-semibold tracking-tight"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-brand-purple to-brand-purple-light text-white shadow-sm">
            <Sparkles className="h-3.5 w-3.5" />
          </span>
          <span className="text-foreground">
            Alatris<span className="text-brand-orange">.</span>
          </span>
        </Link>
      </div>

      <nav className="flex-1 px-3 py-3">
        <p className="px-3 pb-2 text-[0.7rem] font-medium uppercase tracking-wider text-muted-foreground/70">
          Workspace
        </p>
        <ul className="space-y-0.5">
          {NAV_ITEMS.map((item) => {
            const active =
              pathname === item.href || pathname.startsWith(`${item.href}/`);
            const Icon = item.icon;
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  className={cn(
                    "group flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                    active
                      ? "bg-sidebar-accent text-sidebar-accent-foreground"
                      : "text-sidebar-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground"
                  )}
                >
                  <Icon
                    className={cn(
                      "h-4 w-4 transition-colors",
                      active
                        ? "text-brand-purple"
                        : "text-muted-foreground group-hover:text-brand-purple"
                    )}
                    aria-hidden="true"
                  />
                  {item.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="m-3 rounded-xl border border-sidebar-border bg-card/60 p-3">
        <p className="text-xs font-medium text-foreground">AI-native deal room</p>
        <p className="mt-0.5 text-[0.7rem] leading-relaxed text-muted-foreground">
          Ingest, structure, and query every deal document with citations.
        </p>
      </div>
    </aside>
  );
}
