"use client";

import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { BuildBadge } from "@/components/ide/BuildBadge";
import { Badge, Button, Notice, Spinner, formatBytes, timeAgo } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useRequireUser } from "@/lib/auth";
import type { Build } from "@/lib/types";

type Worker = {
  id: string; host: string; runner: string; toolchains: string[]; running: string[]; slots: number;
  cpu_percent: number; cpus: number; memory_used_mb: number; memory_total_mb: number; host_problems: string[]; seen: number;
};
type AuditEntry = { id: number; user_id: string | null; action: string; target: string; ip: string; detail: Record<string, unknown>; at: string };
type Overview = {
  users: number; users_last_day: number; projects: number; builds_last_day: number;
  builds_by_status: Record<string, number>; verified_builds_by_verdict: Record<string, number>;
  queue: { queued: number; claimed_by_workers: number };
  active_builds: Build[]; workers: Worker[];
  storage: { source_blobs_bytes: number; artifacts_bytes: number; logs_bytes: number };
  costs: { currency: string; rate_per_vcpu_hour: number; estimated_total: number; estimated_last_day: number; cpu_hours_total: number; note: string };
  recent_errors: Build[]; suspicious_activity: AuditEntry[];
};
type AdminUser = { id: string; email: string; display_name: string; role: string; email_verified: boolean; disabled: boolean; projects: number; builds: number; created_at: string };

export default function AdminPage() {
  const { user, loading } = useRequireUser();
  const [data, setData] = useState<Overview | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [error, setError] = useState("");
  const [invite, setInvite] = useState("");

  const load = useCallback(async () => {
    try {
      const [overview, list] = await Promise.all([
        api<Overview>("/api/admin/overview"),
        api<{ users: AdminUser[] }>("/api/admin/users?limit=100"),
      ]);
      setData(overview);
      setUsers(list.users);
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    if (user?.role === "admin") {
      void load();
      const timer = setInterval(load, 15000);
      return () => clearInterval(timer);
    }
  }, [user, load]);

  if (loading || !user) return <div className="p-8"><Spinner label="Loading…" /></div>;
  if (user.role !== "admin") return <div><AppHeader /><div className="p-8"><Notice tone="bad">Admins only.</Notice></div></div>;

  const action = async (id: string, what: string) => {
    try {
      await api(`/api/admin/users/${id}/${what}`, { method: "POST" });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div className="min-h-screen">
      <AppHeader />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8">
        <div className="flex items-center gap-3">
          <h1 className="text-xl font-semibold">Administration</h1>
          <Button size="sm" variant="ghost" icon={<RefreshCw size={13} />} onClick={load}>Refresh</Button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {!data ? <Spinner label="Loading…" /> : (
          <>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Stat label="Users" value={data.users} note={`+${data.users_last_day} today`} />
              <Stat label="Projects" value={data.projects} />
              <Stat label="Builds (24 h)" value={data.builds_last_day} note={`${data.queue.queued} queued · ${data.queue.claimed_by_workers} claimed`} />
              <Stat label="Est. cost (24 h)" value={`${data.costs.estimated_last_day.toFixed(2)} ${data.costs.currency}`}
                note={`${data.costs.estimated_total.toFixed(2)} total · ${data.costs.cpu_hours_total} vCPU-h`} />
            </div>
            <p className="-mt-3 text-xs text-muted">{data.costs.note} Rate: {data.costs.rate_per_vcpu_hour} {data.costs.currency} per vCPU-hour (STUDIO_COST_PER_VCPU_HOUR).</p>

            <Section title="Builds">
              <div className="flex flex-wrap gap-2 text-sm">
                {Object.entries(data.builds_by_status).map(([status, count]) => <Badge key={status}>{status}: {count}</Badge>)}
                {Object.entries(data.verified_builds_by_verdict).map(([verdict, count]) => (
                  <Badge key={verdict} tone={verdict === "passed" ? "ok" : verdict === "failed" ? "bad" : "info"}>verified · {verdict}: {count}</Badge>
                ))}
              </div>
              <BuildTable builds={data.active_builds} empty="No active builds." />
            </Section>

            <Section title={`Workers (${data.workers.length} online)`}>
              {data.workers.length === 0 ? <Notice tone="warn">No worker has sent a heartbeat in the last 45 seconds. Builds will wait in the queue.</Notice> : (
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-muted"><tr><th className="py-1">Worker</th><th>Sandbox</th><th>Jobs</th><th>CPU</th><th>Memory</th><th>Toolchains</th></tr></thead>
                  <tbody>
                    {data.workers.map((w) => (
                      <tr key={w.id} className="border-t border-border">
                        <td className="py-1.5 font-mono text-xs">{w.id}{w.host_problems?.length > 0 && <div className="text-bad">{w.host_problems.join("; ")}</div>}</td>
                        <td>{w.runner === "insecure-local" ? <Badge tone="bad">insecure-local</Badge> : <Badge tone="ok">{w.runner}</Badge>}</td>
                        <td>{w.running.length}/{w.slots}</td>
                        <td>{w.cpu_percent.toFixed(0)}% of {w.cpus}</td>
                        <td>{(w.memory_used_mb / 1024).toFixed(1)} / {(w.memory_total_mb / 1024).toFixed(1)} GiB</td>
                        <td className="font-mono text-xs">{w.toolchains.join(", ") || "none"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Section>

            <Section title="Storage">
              <div className="flex flex-wrap gap-6 text-sm">
                <span>Source files: <b>{formatBytes(data.storage.source_blobs_bytes)}</b></span>
                <span>Artifacts: <b>{formatBytes(data.storage.artifacts_bytes)}</b></span>
                <span>Logs: <b>{formatBytes(data.storage.logs_bytes)}</b></span>
              </div>
            </Section>

            <Section title="Recent errors and timeouts"><BuildTable builds={data.recent_errors} empty="None." /></Section>

            <Section title="Suspicious activity">
              {data.suspicious_activity.length === 0 ? <p className="text-sm text-muted">Nothing flagged.</p> : (
                <table className="w-full text-xs">
                  <tbody>
                    {data.suspicious_activity.map((a) => (
                      <tr key={a.id} className="border-t border-border">
                        <td className="py-1 pr-3 text-muted">{timeAgo(a.at)}</td><td className="pr-3 font-medium">{a.action}</td>
                        <td className="pr-3 font-mono">{a.target}</td><td className="pr-3 font-mono">{a.ip}</td>
                        <td className="font-mono text-muted">{JSON.stringify(a.detail)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Section>

            <Section title="Users">
              <div className="mb-2 flex items-center gap-2 text-sm">
                <Button size="sm" onClick={async () => {
                  const result = await api<{ code: string }>("/api/admin/invites", { method: "POST", json: { days_valid: 14 } });
                  setInvite(result.code);
                }}>Create invite code</Button>
                {invite && <span className="font-mono">{invite} <span className="text-muted">(valid 14 days, shown once)</span></span>}
              </div>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted"><tr><th className="py-1">User</th><th>Joined</th><th>Projects</th><th>Builds</th><th>Status</th><th /></tr></thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id} className="border-t border-border">
                      <td className="py-1.5">{u.email} {u.role === "admin" && <Badge>admin</Badge>}</td>
                      <td className="text-muted">{timeAgo(u.created_at)}</td>
                      <td>{u.projects}</td><td>{u.builds}</td>
                      <td>{u.disabled ? <Badge tone="bad">disabled</Badge> : u.email_verified ? <Badge tone="ok">active</Badge> : <Badge tone="warn">unverified</Badge>}</td>
                      <td className="space-x-1 text-right">
                        {u.id !== user.id && (u.disabled
                          ? <Button size="sm" onClick={() => action(u.id, "enable")}>Enable</Button>
                          : <Button size="sm" variant="danger" onClick={() => action(u.id, "disable")}>Disable</Button>)}
                        {!u.email_verified && <Button size="sm" onClick={() => action(u.id, "verify-email")}>Mark verified</Button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Section>
          </>
        )}
      </main>
    </div>
  );
}

function Stat({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <div className="rounded-lg border border-border bg-panel p-4">
      <div className="text-xs text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold">{value}</div>
      {note && <div className="mt-0.5 text-xs text-muted">{note}</div>}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3 rounded-lg border border-border bg-panel p-5">
      <h2 className="font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function BuildTable({ builds, empty }: { builds: Build[]; empty: string }) {
  if (builds.length === 0) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <table className="w-full text-xs">
      <thead className="text-left text-muted"><tr><th className="py-1">Build</th><th>Mode</th><th>Status</th><th>Worker</th><th>Started</th><th>Message</th></tr></thead>
      <tbody>
        {builds.map((b) => (
          <tr key={b.id} className="border-t border-border">
            <td className="py-1 font-mono">{b.id.slice(0, 10)}</td><td>{b.mode}</td><td><BuildBadge build={b} /></td>
            <td className="font-mono">{b.worker_id ?? "–"}</td><td>{timeAgo(b.started_at ?? b.created_at)}</td>
            <td className="text-muted">{b.error_message}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
