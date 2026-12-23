"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AuthCard } from "@/components/AuthCard";
import { Button, Input, Notice } from "@/components/ui";
import { api, errorMessage, setCsrf } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function RegisterPage() {
  const router = useRouter();
  const { refresh } = useAuth();
  const [form, setForm] = useState({ email: "", password: "", display_name: "", invite_code: "" });
  const [mode, setMode] = useState<string>("open");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<{ registration_mode: string }>("/api/auth/config").then((c) => setMode(c.registration_mode)).catch(() => undefined);
  }, []);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const data = await api<{ csrf_token: string }>("/api/auth/register", {
        method: "POST",
        json: { ...form, invite_code: form.invite_code || undefined },
      });
      setCsrf(data.csrf_token);
      await refresh();
      router.push("/dashboard?welcome=1");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value });

  return (
    <AuthCard
      title="Create your account"
      subtitle="You'll get an email to verify your address before your first build."
      footer={
        <>
          Already have an account? <Link className="text-accent" href="/login">Sign in</Link>
        </>
      }
    >
      {mode === "closed" ? (
        <Notice tone="warn">Registration is closed on this Studio right now.</Notice>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          {error && <Notice tone="bad">{error}</Notice>}
          <Input label="Name" autoComplete="name" value={form.display_name} onChange={set("display_name")} maxLength={80} />
          <Input label="Email" type="email" autoComplete="email" required value={form.email} onChange={set("email")} />
          <Input label="Password" type="password" autoComplete="new-password" required minLength={10} value={form.password}
            onChange={set("password")} hint="At least 10 characters." />
          {mode === "invite" && (
            <Input label="Invite code" required value={form.invite_code} onChange={set("invite_code")} />
          )}
          <Button type="submit" variant="primary" className="w-full" loading={busy}>
            Create account
          </Button>
        </form>
      )}
    </AuthCard>
  );
}
