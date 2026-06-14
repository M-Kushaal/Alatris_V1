"use client";

import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { getToken, login } from "@/lib/api";

// Single-tenant session gate. If a token is already stored, render the app. On a
// fresh load with no token, try an empty-password login (works in local dev where
// APP_PASSWORD is unset); if that 401s (a deploy with APP_PASSWORD), show the form.
// api.ts dispatches "alatris:unauthorized" on a 401 so an expired token re-prompts.
export function AuthGate({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [needPassword, setNeedPassword] = useState(false);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let active = true;

    async function bootstrap() {
      if (getToken()) {
        if (active) setReady(true);
        return;
      }
      try {
        await login("");
        if (active) setReady(true);
      } catch {
        if (active) setNeedPassword(true);
      }
    }
    void bootstrap();

    const reprompt = () => {
      setReady(false);
      setNeedPassword(true);
    };
    window.addEventListener("alatris:unauthorized", reprompt);
    return () => {
      active = false;
      window.removeEventListener("alatris:unauthorized", reprompt);
    };
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await login(password);
      setNeedPassword(false);
      setReady(true);
    } catch {
      setError("Incorrect password.");
    } finally {
      setSubmitting(false);
    }
  }

  if (ready) return <>{children}</>;
  if (!needPassword) return null; // brief bootstrap (no flash of the form)

  return (
    <div className="flex h-screen items-center justify-center bg-brand-bg-light">
      <form
        onSubmit={onSubmit}
        className="w-80 space-y-4 rounded-lg border border-neutral-200 bg-white p-6 shadow-sm"
      >
        <h1 className="text-lg font-semibold text-neutral-900">Sign in to Alatris</h1>
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="Password"
          autoFocus
          className="w-full rounded border border-neutral-300 px-3 py-2 text-sm outline-none focus:border-neutral-500"
        />
        {error && <p className="text-sm text-red-600">{error}</p>}
        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded bg-neutral-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
        >
          {submitting ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
