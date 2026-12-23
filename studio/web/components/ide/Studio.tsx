"use client";

import clsx from "clsx";
import { ChevronDown, Hammer, PanelBottom, PanelLeft, PanelRight, Play, ShieldCheck, Square, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, Logo, Modal, Notice, Spinner } from "../ui";
import { BottomPanel, type LiveEvent, type PanelTab } from "./BottomPanel";
import { CodeEditor, type EditorHandle } from "./CodeEditor";
import { FileTree } from "./FileTree";
import { RightPanel, type RightTab } from "./RightPanel";
import { api, ApiError, errorMessage } from "@/lib/api";
import { useRequireUser } from "@/lib/auth";
import { languageFor, markersFromLog } from "@/lib/monaco-languages";
import { ThemeToggle } from "@/lib/theme";
import type { Build, Project, ToolchainInfo } from "@/lib/types";

type Tab = {
  path: string;
  content: string;
  savedContent: string;
  sha: string;
  readOnly: boolean;
  state: "saved" | "dirty" | "saving" | "error";
  error?: string;
};

const ACTIVE = new Set(["queued", "running"]);
const EVENT_KINDS = ["build", "submitted", "queued", "worker_assigned", "vm_starting", "compiler_initialised", "compiling",
  "verifying", "collecting", "running", "artifact", "axioms", "cancel_requested", "cancelled", "error", "finished"];

export function Studio({ projectId }: { projectId: string }) {
  const { user, loading } = useRequireUser();
  const [project, setProject] = useState<Project | null>(null);
  const [loadError, setLoadError] = useState("");
  const [tabs, setTabs] = useState<Tab[]>([]);
  const [activePath, setActivePath] = useState<string | null>(null);
  const [builds, setBuilds] = useState<Build[]>([]);
  const [current, setCurrent] = useState<Build | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [bottomTab, setBottomTab] = useState<PanelTab>("output");
  const [rightTab, setRightTab] = useState<RightTab>("docs");
  const [toolchains, setToolchains] = useState<ToolchainInfo | null>(null);
  const [actionError, setActionError] = useState("");
  const [showLeft, setShowLeft] = useState(true);
  const [showRight, setShowRight] = useState(true);
  const [showBottom, setShowBottom] = useState(true);
  const [bottomHeight, setBottomHeight] = useState(260);
  const [confirmUnproved, setConfirmUnproved] = useState(false);
  const [buildMenu, setBuildMenu] = useState(false);
  const [word, setWord] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const tabsRef = useRef<Tab[]>([]);
  tabsRef.current = tabs;
  const timers = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());
  const editorRef = useRef<EditorHandle | null>(null);
  const sourceRef = useRef<EventSource | null>(null);
  const pendingLines = useRef<string[]>([]);
  const flushScheduled = useRef(false);
  const linesRef = useRef<string[]>([]);
  linesRef.current = lines;

  // ------------------------------------------------------------------ loading

  const loadProject = useCallback(async () => {
    const data = await api<Project>(`/api/projects/${projectId}`);
    setProject(data);
    return data;
  }, [projectId]);

  const loadBuilds = useCallback(async () => {
    const data = await api<{ builds: Build[] }>(`/api/projects/${projectId}/builds?limit=50`);
    setBuilds(data.builds);
    return data.builds;
  }, [projectId]);

  const openFile = useCallback(async (path: string, readOnly = false) => {
    setActivePath(path);
    if (tabsRef.current.some((t) => t.path === path)) return;
    try {
      let content = "";
      let sha = "";
      if (path.startsWith("generated/")) {
        const files = await api<{ files: Record<string, string> }>(`/api/projects/${projectId}/buildfiles`);
        content = files.files[path.slice("generated/".length)] ?? "";
      } else {
        const file = await api<{ content: string; sha256: string }>(`/api/projects/${projectId}/files/${path}`);
        content = file.content;
        sha = file.sha256;
      }
      setTabs((prev) => (prev.some((t) => t.path === path) ? prev : [...prev, { path, content, savedContent: content, sha, readOnly, state: "saved" }]));
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }, [projectId]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    (async () => {
      try {
        const data = await loadProject();
        if (cancelled) return;
        const first = data.files?.find((f) => f.path === "src/main.rt" || f.path === "src/lib.rt") ?? data.files?.find((f) => f.kind === "file");
        if (first) await openFile(first.path);
        const history = await loadBuilds();
        const latest = history.find((b) => b.mode !== "run") ?? history[0];
        if (latest) {
          if (ACTIVE.has(latest.status)) watch(latest);
          else void showFinished(latest);
        }
      } catch (err) {
        setLoadError(err instanceof ApiError && err.status === 404 ? "This project doesn't exist, or it isn't yours." : errorMessage(err));
      }
    })();
    api<ToolchainInfo>("/api/toolchains").then(setToolchains).catch(() => undefined);
    const poll = setInterval(() => api<ToolchainInfo>("/api/toolchains").then(setToolchains).catch(() => undefined), 30000);
    return () => {
      cancelled = true;
      clearInterval(poll);
      sourceRef.current?.close();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, projectId]);

  // ------------------------------------------------------------------ saving

  const saveTab = useCallback(async (path: string) => {
    const tab = tabsRef.current.find((t) => t.path === path);
    if (!tab || tab.readOnly || tab.content === tab.savedContent) return true;
    const content = tab.content;
    setTabs((prev) => prev.map((t) => (t.path === path ? { ...t, state: "saving" } : t)));
    try {
      const saved = await api<{ sha256: string }>(`/api/projects/${projectId}/files/${path}`, {
        method: "PUT",
        json: { content, base_sha256: tab.sha || undefined },
      });
      setTabs((prev) => prev.map((t) => (t.path === path ? {
        ...t, sha: saved.sha256, savedContent: content, state: t.content === content ? "saved" : "dirty", error: undefined,
      } : t)));
      return true;
    } catch (err) {
      setTabs((prev) => prev.map((t) => (t.path === path ? { ...t, state: "error", error: errorMessage(err) } : t)));
      return false;
    }
  }, [projectId]);

  const flushSaves = useCallback(async () => {
    timers.current.forEach((timer) => clearTimeout(timer));
    timers.current.clear();
    const results = await Promise.all(tabsRef.current.filter((t) => t.content !== t.savedContent && !t.readOnly).map((t) => saveTab(t.path)));
    return results.every(Boolean);
  }, [saveTab]);

  const onEdit = (path: string, content: string) => {
    setTabs((prev) => prev.map((t) => (t.path === path ? { ...t, content, state: content === t.savedContent ? "saved" : "dirty" } : t)));
    const existing = timers.current.get(path);
    if (existing) clearTimeout(existing);
    timers.current.set(path, setTimeout(() => {
      timers.current.delete(path);
      void saveTab(path);
    }, 900));
  };

  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (tabsRef.current.some((t) => t.content !== t.savedContent)) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  // ------------------------------------------------------------------ builds and live events

  const applyMarkers = useCallback((logLines: string[]) => {
    const handle = editorRef.current;
    if (!handle) return;
    const { monaco } = handle;
    const found = markersFromLog(logLines);
    for (const model of monaco.editor.getModels()) {
      const path = model.uri.path.replace(/^\//, "");
      const markers = found.filter((m) => m.path === path).map((m) => ({
        startLineNumber: m.line, endLineNumber: m.line, startColumn: m.column, endColumn: model.getLineMaxColumn(Math.min(m.line, model.getLineCount())),
        message: m.message, severity: m.severity === "error" ? monaco.MarkerSeverity.Error : monaco.MarkerSeverity.Warning, source: "rattle (build log)",
      }));
      monaco.editor.setModelMarkers(model, "rattle-build", markers);
    }
  }, []);

  const flushLines = () => {
    flushScheduled.current = false;
    const batch = pendingLines.current;
    pendingLines.current = [];
    if (batch.length) setLines((prev) => prev.concat(batch));
  };

  async function showFinished(build: Build) {
    sourceRef.current?.close();
    setCurrent(build);
    setEvents((build.events ?? []).map((e) => ({ kind: e.kind, message: e.message, ts: String(new Date(e.at).getTime() / 1000) })));
    try {
      const text = await api<string>(`/api/builds/${build.id}/logs`);
      const logLines = text ? text.replace(/\n$/, "").split("\n") : [];
      setLines(logLines);
      if (build.mode !== "run") applyMarkers(logLines);
    } catch {
      setLines([]);
    }
  }

  function watch(build: Build) {
    sourceRef.current?.close();
    setCurrent(build);
    setLines([]);
    setEvents([]);
    pendingLines.current = [];
    const source = new EventSource(`/api/builds/${build.id}/events`);
    sourceRef.current = source;
    source.addEventListener("log", (event) => {
      const data = JSON.parse((event as MessageEvent).data);
      pendingLines.current.push(data.line);
      if (!flushScheduled.current) {
        flushScheduled.current = true;
        requestAnimationFrame(flushLines);
      }
    });
    for (const kind of EVENT_KINDS) {
      source.addEventListener(kind, (event) => {
        const data = JSON.parse((event as MessageEvent).data);
        if (kind === "build") {
          setCurrent(data as Build);
          return;
        }
        setEvents((prev) => [...prev, { kind, message: data.message ?? "", ts: data.ts }]);
        if (["worker_assigned", "compiler_initialised", "verifying", "compiling", "running"].includes(kind)) {
          setCurrent((prev) => (prev ? { ...prev, status: "running" } : prev));
        }
      });
    }
    source.addEventListener("end", async () => {
      source.close();
      flushLines();
      try {
        const detail = await api<Build>(`/api/builds/${build.id}`);
        setCurrent(detail);
        await loadBuilds();
        if (detail.mode !== "run") applyMarkers(linesRef.current);
        if (detail.mode === "verified") setBottomTab((tab) => (tab === "output" && detail.verdict === "failed" ? "verification" : tab));
      } catch {
        /* the next poll fixes it */
      }
    });
    source.onerror = () => {
      // EventSource reconnects by itself and resumes from the last event id.
    };
  }

  async function startBuild(mode: "verified" | "unproved") {
    setActionError("");
    setBuildMenu(false);
    setSubmitting(true);
    try {
      if (!(await flushSaves())) {
        setActionError("A file couldn't be saved, so the build didn't start. Check the tab marked with an error.");
        return;
      }
      const build = await api<Build>(`/api/projects/${projectId}/build`, { method: "POST", json: { mode } });
      setBottomTab("output");
      setShowBottom(true);
      watch(build);
      void loadBuilds();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  async function startRun(stdin: string) {
    setActionError("");
    try {
      const runnable = builds.find((b) => b.mode !== "run" && b.status === "succeeded" && b.artifacts?.some((a) => a.kind === "executable"));
      const build = await api<Build>(`/api/projects/${projectId}/run`, { method: "POST", json: { stdin, build_id: runnable?.id } });
      setBottomTab("run");
      setShowBottom(true);
      watch(build);
      void loadBuilds();
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }

  async function stop() {
    if (!current || !ACTIVE.has(current.status)) return;
    try {
      const updated = await api<Build>(`/api/builds/${current.id}/cancel`, { method: "POST" });
      setCurrent((prev) => (prev ? { ...prev, ...updated } : updated));
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }

  async function retry(build: Build) {
    try {
      const next = await api<Build>(`/api/builds/${build.id}/retry`, { method: "POST" });
      setBottomTab(next.mode === "run" ? "run" : "output");
      watch(next);
      void loadBuilds();
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }

  function selectBuild(build: Build) {
    if (ACTIVE.has(build.status)) watch(build);
    else void showFinished(build);
    setBottomTab(build.mode === "run" ? "run" : "output");
  }

  function jumpTo(line: string) {
    const match = markersFromLog([line])[0];
    if (!match) return;
    void openFile(match.path).then(() => {
      setTimeout(() => {
        const editor = editorRef.current?.editor;
        editor?.revealLineInCenter(match.line);
        editor?.setPosition({ lineNumber: match.line, column: match.column });
        editor?.focus();
      }, 150);
    });
  }

  // ------------------------------------------------------------------ files

  async function refreshFiles() {
    try {
      await loadProject();
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }

  async function newFile(folder: string) {
    const base = folder || "src";
    const suggestion = base.startsWith("src") ? `${base}/module.rt` : `${base}/Lib.antt`;
    const path = prompt("New file path (in src/, specs/, proofs/ or lemmas/):", suggestion)?.trim();
    if (!path) return;
    try {
      await api(`/api/projects/${projectId}/files/${path}`, { method: "PUT", json: { content: "" } });
      await refreshFiles();
      await openFile(path);
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }

  async function newFolder(folder: string) {
    const path = prompt("New folder path:", folder ? `${folder}/new` : "specs")?.trim();
    if (!path) return;
    try {
      await api(`/api/projects/${projectId}/dirs`, { method: "POST", json: { path } });
      await refreshFiles();
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }

  async function rename(path: string) {
    const to = prompt("Rename to:", path)?.trim();
    if (!to || to === path) return;
    try {
      await flushSaves();
      await api(`/api/projects/${projectId}/rename`, { method: "POST", json: { from_path: path, to_path: to } });
      setTabs((prev) => prev.filter((t) => t.path !== path && !t.path.startsWith(path + "/")));
      if (activePath === path) setActivePath(null);
      await refreshFiles();
      if (!path.includes("/") || project?.files?.find((f) => f.path === path)?.kind === "file") void openFile(to);
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }

  async function remove(path: string, kind: "file" | "dir") {
    if (!confirm(kind === "dir" ? `Delete the folder ${path} and everything in it?` : `Delete ${path}?`)) return;
    try {
      await api(`/api/projects/${projectId}/files/${path}`, { method: "DELETE" });
      setTabs((prev) => prev.filter((t) => t.path !== path && !t.path.startsWith(path + "/")));
      if (activePath === path || activePath?.startsWith(path + "/")) setActivePath(null);
      await refreshFiles();
    } catch (err) {
      setActionError(errorMessage(err));
    }
  }

  async function closeTab(path: string) {
    const tab = tabsRef.current.find((t) => t.path === path);
    if (tab && tab.content !== tab.savedContent) await saveTab(path);
    setTabs((prev) => prev.filter((t) => t.path !== path));
    if (activePath === path) {
      const rest = tabsRef.current.filter((t) => t.path !== path);
      setActivePath(rest.length ? rest[rest.length - 1].path : null);
    }
  }

  // ------------------------------------------------------------------ derived state

  const activeTab = tabs.find((t) => t.path === activePath) ?? null;
  const dirtyPaths = useMemo(() => new Set(tabs.filter((t) => t.state !== "saved").map((t) => t.path)), [tabs]);
  const saveState = tabs.some((t) => t.state === "error") ? "error" : tabs.some((t) => t.state === "saving") ? "saving" : tabs.some((t) => t.state === "dirty") ? "dirty" : "saved";
  const busy = current && ACTIVE.has(current.status);
  const runnable = builds.find((b) => b.mode !== "run" && b.status === "succeeded" && b.artifacts?.some((a) => a.kind === "executable")) ?? null;
  const noToolchain = toolchains !== null && !toolchains.default;

  // Resizing the bottom panel.
  const startResize = (event: React.MouseEvent) => {
    const startY = event.clientY;
    const startHeight = bottomHeight;
    const move = (e: MouseEvent) => setBottomHeight(Math.min(Math.max(120, startHeight + startY - e.clientY), window.innerHeight - 200));
    const up = () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };

  if (loading || !user) return <div className="p-8"><Spinner label="Loading…" /></div>;
  if (loadError) return <div className="p-8"><Notice tone="bad">{loadError} <Link className="underline" href="/dashboard">Back to your projects</Link></Notice></div>;
  if (!project) return <div className="p-8"><Spinner label="Opening the project…" /></div>;

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      {/* Top bar */}
      <header className="flex h-11 shrink-0 items-center gap-2 border-b border-border bg-panel px-3">
        <Logo compact />
        <Link href="/dashboard" className="hidden text-sm text-muted hover:text-text sm:inline">Projects</Link>
        <span className="text-muted">/</span>
        <span className="max-w-[30vw] truncate text-sm font-medium" title={project.name}>{project.name}</span>
        <span className="hidden font-mono text-xs text-muted md:inline">{project.crate_name}</span>
        <SaveIndicator state={saveState} />
        <div className="ml-auto flex items-center gap-1.5">
          <div className="relative flex">
            <Button variant="primary" size="sm" className="rounded-r-none" icon={<Hammer size={13} />} loading={submitting}
              disabled={!!busy || noToolchain} onClick={() => startBuild("verified")} title="Build and verify (Ctrl/⌘ + B)">
              Build
            </Button>
            <Button variant="primary" size="sm" className="rounded-l-none border-l border-white/25 px-1.5" disabled={!!busy || noToolchain}
              onClick={() => setBuildMenu((open) => !open)} title="More build options"><ChevronDown size={13} /></Button>
            {buildMenu && (
              <div className="absolute right-0 top-8 z-30 w-64 rounded-md border border-border bg-panel p-1 text-sm shadow-xl">
                <button className="w-full rounded px-2 py-1.5 text-left hover:bg-panel-2" onClick={() => startBuild("verified")}>
                  <div className="font-medium">Verified build</div><div className="text-xs text-muted">Default. Fails unless every proof checks.</div>
                </button>
                <button className="w-full rounded px-2 py-1.5 text-left hover:bg-panel-2" onClick={() => { setBuildMenu(false); setConfirmUnproved(true); }}>
                  <div className="font-medium text-warn">Build without proofs…</div><div className="text-xs text-muted">Faster; Rattle makes no guarantees.</div>
                </button>
              </div>
            )}
          </div>
          <Button size="sm" icon={<ShieldCheck size={13} />} disabled={!!busy || noToolchain} onClick={() => startBuild("verified")} title="Verify: a verified build">
            Verify
          </Button>
          <Button size="sm" variant="ok" icon={<Play size={13} />} disabled={!!busy || !runnable} title={runnable ? "Run the latest executable" : "Build a binary first"}
            onClick={() => { setBottomTab("run"); setShowBottom(true); }}>
            Run
          </Button>
          <Button size="sm" variant="danger" icon={<Square size={11} />} disabled={!busy} onClick={stop} title="Stop the running job">
            Stop
          </Button>
          <span className="mx-1 h-5 w-px bg-border" />
          <button className="hidden rounded p-1.5 text-muted hover:bg-panel-2 md:block" title="Toggle explorer" onClick={() => setShowLeft((v) => !v)}><PanelLeft size={15} /></button>
          <button className="rounded p-1.5 text-muted hover:bg-panel-2" title="Toggle bottom panel" onClick={() => setShowBottom((v) => !v)}><PanelBottom size={15} /></button>
          <button className="hidden rounded p-1.5 text-muted hover:bg-panel-2 md:block" title="Toggle side panel" onClick={() => setShowRight((v) => !v)}><PanelRight size={15} /></button>
          <ThemeToggle />
          <Link href="/settings" className="ml-1 flex h-7 w-7 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent" title={user.email}>
            {(user.display_name || user.email).slice(0, 1).toUpperCase()}
          </Link>
        </div>
      </header>

      {(actionError || noToolchain || !user.email_verified) && (
        <div className="shrink-0 border-b border-border bg-panel px-3 py-1.5 text-xs">
          {actionError && <span className="mr-3 text-bad">{actionError} <button className="underline" onClick={() => setActionError("")}>dismiss</button></span>}
          {noToolchain && <span className="mr-3 text-warn">No Rattle toolchain is installed on this Studio yet: you can edit, but not build.</span>}
          {!user.email_verified && <span className="text-warn">Verify your email address to start building.</span>}
        </div>
      )}

      <div className="flex min-h-0 flex-1">
        {showLeft && (
          <aside className="hidden w-60 shrink-0 border-r border-border bg-panel md:block">
            <FileTree
              files={project.files ?? []}
              generated={Object.keys(project.generated_files ?? {})}
              activePath={activePath}
              dirtyPaths={dirtyPaths}
              onOpen={(path, readOnly) => void openFile(path, readOnly)}
              onNewFile={newFile}
              onNewFolder={newFolder}
              onRename={rename}
              onDelete={remove}
            />
          </aside>
        )}

        <main className="flex min-w-0 flex-1 flex-col">
          {/* Editor tabs */}
          <div className="flex h-9 shrink-0 items-end overflow-x-auto border-b border-border bg-panel scroll-thin">
            {tabs.map((tab) => (
              <div key={tab.path} onClick={() => setActivePath(tab.path)}
                className={clsx("group flex h-9 cursor-pointer items-center gap-1.5 border-r border-border px-3 text-[13px]",
                  tab.path === activePath ? "bg-bg text-text" : "text-muted hover:text-text")}
                title={tab.error ?? tab.path}>
                <span className={clsx(tab.state === "error" && "text-bad")}>{tab.path.split("/").pop()}</span>
                {tab.readOnly && <Badge>read-only</Badge>}
                {tab.state === "dirty" || tab.state === "saving" ? (
                  <span className="h-2 w-2 rounded-full bg-accent" />
                ) : (
                  <button className="rounded p-0.5 opacity-0 hover:bg-panel-2 group-hover:opacity-100" onClick={(e) => { e.stopPropagation(); void closeTab(tab.path); }}>
                    <X size={12} />
                  </button>
                )}
              </div>
            ))}
          </div>
          <div className="relative min-h-0 flex-1">
            {activeTab ? (
              <>
                {activeTab.path.endsWith(".rt") && (
                  <div className="pointer-events-none absolute right-4 top-1 z-10 rounded bg-panel-2/80 px-1.5 py-0.5 text-[10px] text-muted" title="Upstream ships no grammar for .rt files; this highlighting is Rust's plus Rattle's contract words.">
                    Rattle · approximate highlighting
                  </div>
                )}
                <CodeEditor
                  path={activeTab.path}
                  value={activeTab.content}
                  language={languageFor(activeTab.path)}
                  readOnly={activeTab.readOnly}
                  onChange={(value) => !activeTab.readOnly && onEdit(activeTab.path, value)}
                  onReady={(handle) => {
                    editorRef.current = handle;
                    handle.editor.onDidChangeCursorPosition(() => {
                      const model = handle.editor.getModel();
                      const position = handle.editor.getPosition();
                      if (model && position) setWord(model.getWordAtPosition(position)?.word ?? "");
                    });
                    applyMarkers(linesRef.current);
                  }}
                  onSaveShortcut={() => void flushSaves()}
                  onBuildShortcut={() => !busy && !noToolchain && void startBuild("verified")}
                />
              </>
            ) : (
              <div className="flex h-full items-center justify-center text-sm text-muted">Open a file from the explorer.</div>
            )}
          </div>
          {showBottom && (
            <>
              <div onMouseDown={startResize} className="h-1 shrink-0 cursor-row-resize bg-border/60 hover:bg-accent/60" />
              <div style={{ height: bottomHeight }} className="shrink-0">
                <BottomPanel tab={bottomTab} setTab={setBottomTab} current={current} lines={lines} events={events} builds={builds}
                  runnable={runnable} onRun={startRun} onRetry={retry} onSelect={selectBuild} onJumpTo={jumpTo} />
              </div>
            </>
          )}
        </main>

        {showRight && (
          <aside className="hidden w-80 shrink-0 border-l border-border lg:block">
            <RightPanel tab={rightTab} setTab={setRightTab} project={project}
              onProjectChange={(p) => setProject((prev) => ({ ...prev, ...p }))}
              toolchains={toolchains} word={word} language={activeTab ? languageFor(activeTab.path) : ""} />
          </aside>
        )}
      </div>

      {confirmUnproved && (
        <Modal title="Build without proofs?" onClose={() => setConfirmUnproved(false)}>
          <Notice tone="warn" className="mb-3">
            An unproved build skips every proof. Upstream: &quot;Rattle makes no guarantees for these builds, and even safe
            code can corrupt memory.&quot;
          </Notice>
          <p className="mb-4 text-sm text-muted">
            The executable is labelled UNPROVED in its name, in history and when you run it. It is never shown as verified.
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setConfirmUnproved(false)}>Cancel</Button>
            <Button variant="primary" onClick={() => { setConfirmUnproved(false); void startBuild("unproved"); }}>Build without proofs</Button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function SaveIndicator({ state }: { state: "saved" | "saving" | "dirty" | "error" }) {
  const text = { saved: "All changes saved", saving: "Saving…", dirty: "Unsaved changes", error: "Save failed" }[state];
  return (
    <span className={clsx("ml-2 hidden text-xs sm:inline", state === "error" ? "text-bad" : state === "saved" ? "text-muted" : "text-accent")}>
      {text}
    </span>
  );
}
