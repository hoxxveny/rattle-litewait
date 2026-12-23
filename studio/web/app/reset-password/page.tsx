"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { AuthCard } from "@/components/AuthCard";
import { Button, Input, Notice } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";

function ResetForm() {
  const token = useSearchParams().get("token") ?? "";
  const [password, setPassword] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/auth/password-reset/confirm", { method: "POST", json: { token, new_password: password } });
      setDone(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard title="Choose a new password">
      {done ? (
        <Notice tone="ok">
          Your password is changed, and you've been signed out everywhere. <Link className="underline" href="/login">Sign in</Link>.
        </Notice>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          {error && <Notice tone="bad">{error}</Notice>}
          <Input label="New password" type="password" autoComplete="new-password" required minLength={10}
            value={password} onChange={(e) => setPassword(e.target.value)} hint="At least 10 characters." />
          <Button type="submit" variant="primary" className="w-full" loading={busy} disabled={!token}>
            Change password
          </Button>
        </form>
      )}
    </AuthCard>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense>
      <ResetForm />
    </Suspense>
  );
}
