"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronRight } from "lucide-react";

import { CommandMenu } from "@/components/command-menu";

type Crumb = { label: string; href?: string };

function crumbsFor(pathname: string): Crumb[] {
  const parts = pathname.split("/").filter(Boolean);
  if (parts[0] !== "deals") {
    return [{ label: "Workspace" }];
  }
  const crumbs: Crumb[] = [{ label: "Deals", href: "/deals" }];
  if (parts[1]) {
    crumbs.push({ label: "Deal", href: `/deals/${parts[1]}` });
  }
  if (parts[2]) {
    const leaf = parts[2][0].toUpperCase() + parts[2].slice(1);
    crumbs.push({ label: leaf });
  }
  return crumbs;
}

export function TopBar() {
  const pathname = usePathname();
  const crumbs = crumbsFor(pathname);

  return (
    <header className="flex h-16 shrink-0 items-center justify-between border-b border-border bg-background/80 px-8 backdrop-blur-sm">
      <nav className="flex items-center gap-1.5 text-sm">
        {crumbs.map((crumb, index) => {
          const last = index === crumbs.length - 1;
          return (
            <span key={index} className="flex items-center gap-1.5">
              {index > 0 ? (
                <ChevronRight className="h-3.5 w-3.5 text-muted-foreground/50" />
              ) : null}
              {crumb.href && !last ? (
                <Link
                  href={crumb.href}
                  className="text-muted-foreground transition-colors hover:text-foreground"
                >
                  {crumb.label}
                </Link>
              ) : (
                <span
                  className={
                    last ? "font-medium text-foreground" : "text-muted-foreground"
                  }
                >
                  {crumb.label}
                </span>
              )}
            </span>
          );
        })}
      </nav>

      <div className="flex items-center gap-3">
        <CommandMenu />
        <div
          className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-brand-purple to-brand-purple-light text-xs font-semibold text-white"
          aria-hidden="true"
        >
          F
        </div>
      </div>
    </header>
  );
}
