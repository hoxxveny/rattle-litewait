"use client";

import { FolderOpen, Plus, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { BuildBadge } from "@/components/ide/BuildBadge";
import { Badge, Button, Input, Modal, Notice, Spinner, timeAgo } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useRequireUser } from "@/lib/auth";
import type { Project, Template, ToolchainInfo } from "@/lib/types";

export default function Dashboard() {
  const { user, loading, refresh } = useRequireUser();
  const router = useRouter();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [toolchains, setToolchains] = useState<ToolchainInfo | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [error, setError] = useState("");
  const [resent, setResent] = useState(false);
  const importInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const [p, t, tc] = await Promise.all([
        api<{ projects: Project[] }>("/api/projects"),
        api<{ templates: Template[] }>("/api/templates"),
        api<ToolchainInfo>("/api/toolchains"),
      ]);
      setProjects(p.projects);
      setTemplates(t.templates);
      setToolchains(tc);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  async function importArchive(file: File) {
    const form = new FormData();
    form.append("archive", file);
    form.append("name", file.name.replace(/\.zip$/i, ""));
    try {
      const data = await api<{ project: Project; skipped: string[] }>("/api/projects/import", { method: "POST", body: form });
      if (data.skipped.length) alert(`Imported. Skipped ${data.skipped.length} files that a project can't hold:\n${data.skipped.slice(0, 15).join("\n")}`);
      router.push(`/studio/${data.project.id}`);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  async function remove(project: Project) {
    if (!confirm(`Delete "${project.name}" and all its builds? This can't be undone.`)) return;
    try {
      await api(`/api/projects/${project.id}`, { method: "DELETE" });
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  if (loading || !user) return <div className="p-8"><Spinner label="Loading…" /></div>;

  return (
    <div className="min-h-screen">
      <AppHeader />
      <main className="mx-auto max-w-6xl px-4 py-8">
        {!user.email_verified && (
          <Notice tone="warn" className="mb-4 flex flex-wrap items-center gap-2">
            Verify your email address before your first build. Check your inbox for the link.
            <button
              className="underline"
              disabled={resent}
              onClick={async () => {
                await api("/api/auth/resend-verification", { method: "POST" }).catch(() => undefined);
                setResent(true);
                void refresh();
              }}
            >
              {resent ? "Sent again" : "Send it again"}
            </button>
          </Notice>
        )}
        {toolchains && !toolchains.default && (
          <Notice tone="warn" className="mb-4">
            No Rattle toolchain is installed on this Studio yet, so you can write code but can't build it. An
            administrator has to build and register one.
          </Notice>
        )}
        {toolchains?.default && toolchains.workers_online === 0 && (
          <Notice tone="warn" className="mb-4">
            No build worker is online right now. Builds you start will wait in the queue until one comes back.
          </Notice>
        )}
        {error && <Notice tone="bad" className="mb-4">{error}</Notice>}

        <div className="mb-6 flex flex-wrap items-center gap-3">
          <h1 className="text-xl font-semibold">Your projects</h1>
          <div className="ml-auto flex gap-2">
            <input ref={importInput} type="file" accept=".zip,application/zip" hidden
              onChange={(e) => e.target.files?.[0] && importArchive(e.target.files[0])} />
            <Button icon={<Upload size={14} />} onClick={() => importInput.current?.click()}>Import .zip</Button>
            <Button variant="primary" icon={<Plus size={14} />} onClick={() => setShowNew(true)}>New project</Button>
          </div>
        </div>

        {projects === null ? (
          <Spinner label="Loading projects…" />
        ) : projects.length === 0 ? (
          <div className="rounded-lg border border-dashed border-border p-10 text-center">
            <p className="mb-4 text-muted">No projects yet. Start from one of upstream&apos;s example programs.</p>
            <Button variant="primary" icon={<Plus size={14} />} onClick={() => setShowNew(true)}>New project</Button>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((project) => (
              <div key={project.id} className="group rounded-lg border border-border bg-panel p-4 hover:border-accent/50">
                <div className="flex items-start gap-2">
                  <Link href={`/studio/${project.id}`} className="min-w-0 flex-1">
                    <h3 className="truncate font-semibold">{project.name}</h3>
                    <p className="font-mono text-xs text-muted">{project.crate_name} · {project.kind}</p>
                  </Link>
                  <button title="Delete project" onClick={() => remove(project)}
                    className="rounded p-1 text-muted opacity-0 hover:bg-bad-soft hover:text-bad group-hover:opacity-100">
                    <Trash2 size={14} />
                  </button>
                </div>
                <div className="mt-3 flex items-center gap-2 text-xs text-muted">
                  {project.last_build ? <BuildBadge build={project.last_build} /> : <Badge>not built yet</Badge>}
                  <span className="ml-auto">edited {timeAgo(project.updated_at)}</span>
                </div>
                <Link href={`/studio/${project.id}`} className="mt-3 flex items-center gap-1 text-sm text-accent">
                  <FolderOpen size={14} /> Open in Studio
                </Link>
              </div>
            ))}
          </div>
        )}
      </main>
      {showNew && <NewProjectModal templates={templates} onClose={() => setShowNew(false)} />}
    </div>
  );
}

function NewProjectModal({ templates, onClose }: { templates: Template[]; onClose: () => void }) {
  const router = useRouter();
  const [name, setName] = useState("");
  const [templateId, setTemplateId] = useState("hello");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const groups = useMemo(() => {
    const byCategory = new Map<string, Template[]>();
    for (const t of templates) byCategory.set(t.category, [...(byCategory.get(t.category) ?? []), t]);
    return [...byCategory.entries()];
  }, [templates]);
  const chosen = templates.find((t) => t.id === templateId);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const project = await api<Project>("/api/projects", {
        method: "POST",
        json: { name: name || chosen?.title || "New project", kind: chosen?.kind ?? "binary", template_id: templateId },
      });
      router.push(`/studio/${project.id}`);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal title="New project" onClose={onClose} wide>
      <form onSubmit={create} className="space-y-4">
        {error && <Notice tone="bad">{error}</Notice>}
        <Input label="Project name" placeholder={chosen?.title ?? "My crate"} value={name} onChange={(e) => setName(e.target.value)} maxLength={80} autoFocus />
        <div>
          <div className="mb-1 text-sm font-medium">Start from an upstream example</div>
          <p className="mb-2 text-xs text-muted">
            Every template is copied unchanged from anthropics/rattle. &quot;Untested&quot; means it hasn&apos;t been built with
            this Studio&apos;s toolchain yet.
          </p>
          <div className="max-h-80 space-y-3 overflow-auto rounded-md border border-border p-2 scroll-thin">
            {groups.map(([category, items]) => (
              <div key={category}>
                <div className="px-1 pb-1 text-xs font-medium uppercase tracking-wide text-muted">{category}</div>
                <div className="grid gap-1.5 sm:grid-cols-2">
                  {items.map((t) => (
                    <button type="button" key={t.id} onClick={() => setTemplateId(t.id)}
                      className={`rounded-md border p-2 text-left text-sm ${templateId === t.id ? "border-accent bg-accent-soft" : "border-border hover:bg-panel-2"}`}>
                      <div className="flex items-center gap-1.5">
                        <span className="font-medium">{t.title}</span>
                        <span className="ml-auto">
                          {t.status === "works" ? <Badge tone="ok">builds</Badge> : t.status === "fails" ? <Badge tone="bad">fails</Badge> : <Badge>untested</Badge>}
                        </span>
                      </div>
                      <div className="mt-0.5 line-clamp-2 text-xs text-muted">{t.description}</div>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={busy}>Create project</Button>
        </div>
      </form>
    </Modal>
  );
}
