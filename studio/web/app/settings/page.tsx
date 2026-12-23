"use client";

import { useEffect, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { Badge, Button, Input, Notice, Spinner } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useRequireUser } from "@/lib/auth";

export default function SettingsPage() {
  const { user, loading, refresh } = useRequireUser();
  const [name, setName] = useState("");
  const [passwords, setPasswords] = useState({ current_password: "", new_password: "" });
  const [profileMessage, setProfileMessage] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [passwordMessage, setPasswordMessage] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);

  useEffect(() => {
    if (user) setName(user.display_name);
  }, [user]);

  if (loading || !user) return <div className="p-8"><Spinner label="Loading…" /></div>;

  return (
    <div className="min-h-screen">
      <AppHeader />
      <main className="mx-auto max-w-xl space-y-6 px-4 py-10">
        <h1 className="text-xl font-semibold">Account</h1>
        <section className="space-y-3 rounded-lg border border-border bg-panel p-5">
          <div className="flex items-center gap-2 text-sm">
            <span className="text-muted">Email</span> <span>{user.email}</span>
            {user.email_verified ? <Badge tone="ok">verified</Badge> : <Badge tone="warn">not verified</Badge>}
            {user.role === "admin" && <Badge>admin</Badge>}
          </div>
          {profileMessage && <Notice tone={profileMessage.tone}>{profileMessage.text}</Notice>}
          <Input label="Display name" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
          <Button variant="primary" onClick={async () => {
            try {
              await api("/api/auth/profile", { method: "PUT", json: { display_name: name } });
              await refresh();
              setProfileMessage({ tone: "ok", text: "Saved." });
            } catch (err) {
              setProfileMessage({ tone: "bad", text: errorMessage(err) });
            }
          }}>Save</Button>
        </section>
        <section className="space-y-3 rounded-lg border border-border bg-panel p-5">
          <h2 className="font-semibold">Change password</h2>
          {passwordMessage && <Notice tone={passwordMessage.tone}>{passwordMessage.text}</Notice>}
          <Input label="Current password" type="password" autoComplete="current-password" value={passwords.current_password}
            onChange={(e) => setPasswords({ ...passwords, current_password: e.target.value })} />
          <Input label="New password" type="password" autoComplete="new-password" minLength={10} value={passwords.new_password}
            onChange={(e) => setPasswords({ ...passwords, new_password: e.target.value })} hint="At least 10 characters. Other devices are signed out." />
          <Button variant="primary" onClick={async () => {
            try {
              await api("/api/auth/change-password", { method: "POST", json: passwords });
              setPasswords({ current_password: "", new_password: "" });
              setPasswordMessage({ tone: "ok", text: "Password changed. Your other sessions were signed out." });
            } catch (err) {
              setPasswordMessage({ tone: "bad", text: errorMessage(err) });
            }
          }}>Change password</Button>
        </section>
      </main>
    </div>
  );
}
