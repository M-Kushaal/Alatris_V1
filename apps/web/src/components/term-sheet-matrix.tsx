"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  TERM_SHEET_FIELDS,
  buyerLabel,
  fieldValue,
  termSheets,
} from "@/lib/term-sheet";
import type { ItemOut } from "@/lib/api";

export function TermSheetMatrix({ items }: { items: ItemOut[] }) {
  const sheets = termSheets(items);
  if (sheets.length === 0) {
    return null;
  }

  return (
    <Card className="border-border">
      <CardHeader>
        <CardTitle className="text-base">Term-sheet comparison</CardTitle>
        <p className="text-sm text-muted-foreground">
          Fields auto-extracted from {sheets.length} term sheet
          {sheets.length === 1 ? "" : "s"}. Click a document for the source.
        </p>
      </CardHeader>
      <CardContent>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr>
                <th className="sticky left-0 z-10 bg-card px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  Field
                </th>
                {sheets.map((sheet) => (
                  <th
                    key={sheet.id}
                    className="min-w-[10rem] px-3 py-2 text-left font-semibold text-foreground"
                  >
                    {buyerLabel(sheet)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {TERM_SHEET_FIELDS.map((field) => (
                <tr
                  key={field.key}
                  className="group border-t border-border transition-colors hover:bg-secondary/40"
                >
                  <td className="sticky left-0 z-10 bg-card px-3 py-2.5 font-medium text-muted-foreground group-hover:bg-secondary/40">
                    {field.label}
                  </td>
                  {sheets.map((sheet) => {
                    const value = fieldValue(sheet.extracted_fields, field.key);
                    return (
                      <td
                        key={sheet.id}
                        className={
                          value
                            ? "px-3 py-2.5 tabular-nums text-foreground"
                            : "px-3 py-2.5 text-muted-foreground/40"
                        }
                      >
                        {value ?? "—"}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}
