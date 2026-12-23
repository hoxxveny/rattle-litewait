"use client";

import clsx from "clsx";
import { AlertTriangle, CheckCircle2, Download, Play, RotateCcw, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, formatBytes, timeAgo } from "../ui";
import { BuildBadge } from "./BuildBadge";
import type { Build } from "@/lib/types";

export type LiveEvent = { kind: string; message: string; ts?: string };
export type PanelTab = "output" | "verification" | "run" | "history";

const MAX_RENDERED_LINES = 5000;

const EVENT_LABELS: Record<string, string> = {
  build: "Build loaded",
  submitted: "Job submitted",
  queued: "Queued",
  worker_assigned: "Worker assigned",
  vm_starting: "Sandbox starting",
  compiler_initialised: "Compiler initialised",
  compiling: "Compiling (no proofs)",
  verifying: "Compiling and verifying",
  collecting: "Collecting outputs",
  running: "Program running",
  artifact: "Artifact stored",
  axioms: "Axioms",
  cancel_requested: "Cancel requested",
  cancelled: "Cancelled",
  error: "Error",
  finished: "Finished",
};

type Props = {
  tab: PanelTab;
  setTab: (tab: PanelTab) => void;
  current: Build | null;
  lines: string[];
  events: LiveEvent[];
  builds: Build[];
  runnable: Build | null;
  onRun: (stdin: string) => void;
  onRetry: (build: Build) => void;
  onSelect: (build: Build) => void;
  onJumpTo: (line: string) => void;
};

export function BottomPanel({ tab, setTab, current, lines, events, builds, runnable, onRun, onRetry, onSelect, onJumpTo }: Props) {
  const latestVerified = builds.find((b) => b.mode === "verified");
  const latestRun = builds.find((b) => b.mode === "run");
  return (
    <div className="flex h-full flex-col bg-panel">
      <div className="flex h-8 shrink-0 items-center gap-1 border-b border-border px-2 text-xs">
        {(["output", "verification", "run", "history"] as PanelTab[]).map((name) => (
          <button key={name} onClick={() => setTab(name)}
            className={clsx("h-7 rounded px-2.5 capitalize", tab === name ? "bg-panel-2 font-medium text-text" : "text-muted hover:text-text")}>
            {name === "output" ? "Build output" : name === "verification" ? "Verification" : name === "run" ? "Run" : "History"}
          </button>
        ))}
        {current && (
          <span className="ml-auto flex items-center gap-2 text-muted">
            <span className="font-mono">{current.mode}</span> · <BuildBadge build={current} />
          </span>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-hidden">
        {tab === "output" && <OutputView current={current} lines={lines} events={events} onJumpTo={onJumpTo} />}
        {tab === "verification" && <VerificationView build={current?.mode === "verified" ? current : latestVerified ?? null}
          lines={current?.mode === "verified" ? lines : []} events={current?.mode === "verified" ? events : []} onJumpTo={onJumpTo} />}
        {tab === "run" && <RunView runnable={runnable} current={current?.mode === "run" ? current : latestRun ?? null}
          lines={current?.mode === "run" ? lines : []} onRun={onRun} />}
        {tab === "history" && <HistoryView builds={builds} current={current} onRetry={onRetry} onSelect={onSelect} />}
      </div>
    </div>
  );
}

function useAutoScroll(dependency: unknown) {
  const ref = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  useEffect(() => {
    const el = ref.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [dependency]);
  const onScroll = () => {
    const el = ref.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  };
  return { ref, onScroll };
}

function lineTone(line: string): string {
  if (/\berror\b|\bERROR\b|FAILED|refused/.test(line)) return "text-bad";
  if (/\bwarning\b|WARNING|UNPROVED/i.test(line)) return "text-warn";
  if (/\bopen\b.*\bgoal|\bgoal\b|\bopen `/.test(line)) return "text-accent";
  return "";
}

function OutputView({ current, lines, events, onJumpTo }: { current: Build | null; lines: string[]; events: LiveEvent[]; onJumpTo: (line: string) => void }) {
  const shown = lines.length > MAX_RENDERED_LINES ? lines.slice(-MAX_RENDERED_LINES) : lines;
  const { ref, onScroll } = useAutoScroll(lines.length + events.length);
  if (!current) {
    return <div className="p-4 text-sm text-muted">Press <b>Build</b> (Ctrl/⌘ + B) to compile and verify this project on a remote worker. The compiler&apos;s real output appears here as it runs.</div>;
  }
  return (
    <div className="flex h-full">
      <div className="hidden w-56 shrink-0 overflow-auto border-r border-border p-2 text-xs md:block scroll-thin">
        <div className="mb-1 font-semibold text-muted">Events from the worker</div>
        {events.filter((e) => e.kind !== "build").map((event, index) => (
          <div key={index} className="mb-1.5">
            <div className={clsx("font-medium", event.kind === "error" && "text-bad", event.kind === "finished" && "text-text")}>
              {EVENT_LABELS[event.kind] ?? event.kind}
              {event.ts && <span className="ml-1 font-normal text-muted">{new Date(Number(event.ts) * 1000).toLocaleTimeString()}</span>}
            </div>
            {event.message && <div className="break-words text-muted">{event.message}</div>}
          </div>
        ))}
      </div>
      <div ref={ref} onScroll={onScroll} className="flex-1 overflow-auto bg-bg/40 p-2 font-mono text-[12px] leading-[1.55] scroll-thin">
        {lines.length > MAX_RENDERED_LINES && (
          <div className="mb-2 text-muted">Showing the last {MAX_RENDERED_LINES} lines. <a className="underline" href={`/api/builds/${current.id}/logs`} target="_blank">Open the full log</a>.</div>
        )}
        {shown.length === 0 && <div className="text-muted">{current.status === "queued" ? "Waiting for a worker…" : current.status === "running" ? "Waiting for output…" : "No output."}</div>}
        {shown.map((line, index) => (
          <div key={index} className={clsx("log-line", lineTone(line))} onDoubleClick={() => onJumpTo(line)}>{line || "\u00a0"}</div>
        ))}
        {current.log_truncated && <div className="mt-2 text-warn">The log hit its size limit; later lines weren&apos;t kept.</div>}
      </div>
    </div>
  );
}

function VerificationView({ build, lines, events, onJumpTo }: { build: Build | null; lines: string[]; events: LiveEvent[]; onJumpTo: (line: string) => void }) {
  const mentions = useMemo(() => lines.filter((l) => /\bopen\b|\bgoal|\berror\b|\bunproved\b|\baxiom/i.test(l)).slice(0, 400), [lines]);
  const axiomsEvent = [...events].reverse().find((e) => e.kind === "axioms");
  const axiomsArtifact = build?.artifacts?.find((a) => a.kind === "axioms");
  if (!build) {
    return <div className="p-4 text-sm text-muted">No verified build yet. Verified is the default build mode: the build fails unless every proof checks.</div>;
  }
  const finished = !["queued", "running"].includes(build.status);
  return (
    <div className="h-full overflow-auto p-4 text-sm scroll-thin">
      <div className="mb-3 flex items-center gap-2">
        {!finished ? (
          <Badge>checking…</Badge>
        ) : build.verdict === "passed" ? (
          <span className="flex items-center gap-1.5 font-semibold text-ok"><ShieldCheck size={18} /> Verified: the toolchain checked every proof</span>
        ) : (
          <span className="flex items-center gap-1.5 font-semibold text-bad"><ShieldAlert size={18} /> Not verified</span>
        )}
        <span className="ml-auto text-xs text-muted">build {build.id.slice(0, 8)} · exit {build.exit_code ?? "–"} · {build.toolchain_version}</span>
      </div>
      {finished && build.verdict !== "passed" && (
        <p className="mb-3 text-muted">
          {build.status === "timed_out" ? "The build hit its time limit." : build.status === "error" ? `The worker reported an error: ${build.error_message}` :
            "Compilation or proof checking failed. The compiler prints each open goal with what is known at that point; the lines below are filtered from the log, and the Build output tab has everything."}
        </p>
      )}
      {(axiomsEvent || axiomsArtifact) && (
        <div className="mb-3">
          <div className="mb-1 font-medium">Axioms this verdict relies on</div>
          <pre className="whitespace-pre-wrap rounded-md border border-border bg-panel-2 p-2 font-mono text-xs">{axiomsEvent?.message || "(see the .verdict.axioms artifact)"}</pre>
        </div>
      )}
      {mentions.length > 0 && (
        <div>
          <div className="mb-1 font-medium">Lines that mention goals, errors or axioms</div>
          <div className="rounded-md border border-border bg-panel-2 p-2 font-mono text-xs">
            {mentions.map((line, i) => (
              <div key={i} className={clsx("log-line cursor-pointer hover:underline", lineTone(line))} onClick={() => onJumpTo(line)}>{line}</div>
            ))}
          </div>
        </div>
      )}
      <p className="mt-4 text-xs text-muted">
        Rattle prints nothing about proofs that pass except the axioms they rely on, so Studio doesn&apos;t list passed
        obligations. A verdict is only as strong as the contracts it checks; see the threat model in Docs.
      </p>
    </div>
  );
}

function RunView({ runnable, current, lines, onRun }: { runnable: Build | null; current: Build | null; lines: string[]; onRun: (stdin: string) => void }) {
  const [stdin, setStdin] = useState("");
  const { ref, onScroll } = useAutoScroll(lines.length);
  return (
    <div className="flex h-full flex-col gap-2 p-3 text-sm md:flex-row">
      <div className="flex w-full flex-col gap-2 md:w-72">
        {runnable ? (
          <div className="text-xs text-muted">
            Runs the executable from build {runnable.id.slice(0, 8)} ({timeAgo(runnable.finished_at)}),{" "}
            {runnable.mode === "verified" ? <span className="text-ok">verified</span> : <span className="font-semibold text-warn">UNPROVED</span>}.
            It runs in a sandbox with no network, and with time, memory and output limits.
          </div>
        ) : (
          <div className="text-xs text-muted">Build a binary first; then you can run it here.</div>
        )}
        <textarea value={stdin} onChange={(e) => setStdin(e.target.value)} placeholder="Standard input (optional)"
          className="h-24 w-full resize-none rounded-md border border-border bg-panel-2 p-2 font-mono text-xs outline-none focus:border-accent md:h-full" />
        <Button variant="ok" icon={<Play size={14} />} disabled={!runnable} onClick={() => onRun(stdin)}>Run</Button>
      </div>
      <div ref={ref} onScroll={onScroll} className="min-h-0 flex-1 overflow-auto rounded-md border border-border bg-bg/40 p-2 font-mono text-[12px] scroll-thin">
        {!current && <div className="text-muted">The program&apos;s output appears here.</div>}
        {lines.map((line, i) => <div key={i} className="log-line">{line || "\u00a0"}</div>)}
        {current && !["queued", "running"].includes(current.status) && (
          <div className={clsx("mt-2 border-t border-border pt-2 font-sans text-xs", current.status === "succeeded" ? "text-ok" : "text-bad")}>
            {current.events?.slice(-1)[0]?.message ?? `${current.status}, exit ${current.exit_code ?? "?"}`}
          </div>
        )}
      </div>
    </div>
  );
}

function HistoryView({ builds, current, onRetry, onSelect }: { builds: Build[]; current: Build | null; onRetry: (b: Build) => void; onSelect: (b: Build) => void }) {
  if (builds.length === 0) return <div className="p-4 text-sm text-muted">No builds yet.</div>;
  return (
    <div className="h-full overflow-auto scroll-thin">
      <table className="w-full text-xs">
        <thead className="sticky top-0 bg-panel text-left text-muted">
          <tr>
            <th className="px-3 py-1.5 font-medium">When</th>
            <th className="px-2 font-medium">Mode</th>
            <th className="px-2 font-medium">Result</th>
            <th className="px-2 font-medium">Time</th>
            <th className="px-2 font-medium">Toolchain</th>
            <th className="px-2 font-medium">Artifacts</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {builds.map((build) => (
            <tr key={build.id} onClick={() => onSelect(build)}
              className={clsx("cursor-pointer border-t border-border hover:bg-panel-2", current?.id === build.id && "bg-accent-soft")}>
              <td className="px-3 py-1.5">{timeAgo(build.created_at)}</td>
              <td className="px-2 font-mono">{build.mode === "unproved" ? <span className="text-warn">unproved</span> : build.mode}</td>
              <td className="px-2"><BuildBadge build={build} /></td>
              <td className="px-2 text-muted">{build.wall_seconds != null ? `${build.wall_seconds.toFixed(1)}s` : "–"}</td>
              <td className="px-2 font-mono text-muted">{build.toolchain_version.slice(0, 22)}</td>
              <td className="px-2">
                {(build.artifacts ?? []).map((a) => (
                  <a key={a.id} href={`/api/builds/${build.id}/artifacts/${a.id}/download`} onClick={(e) => e.stopPropagation()}
                    className="mr-2 inline-flex items-center gap-0.5 text-accent hover:underline" title={`${a.name}, ${formatBytes(a.size)}, sha256 ${a.sha256.slice(0, 12)}…`}>
                    <Download size={11} />{a.kind}{a.kind === "executable" && !a.proved && " (unproved)"}
                  </a>
                ))}
              </td>
              <td className="px-2 text-right">
                {!["queued", "running"].includes(build.status) && (
                  <button title="Retry: build the same snapshot again" onClick={(e) => { e.stopPropagation(); onRetry(build); }}
                    className="rounded p-1 text-muted hover:bg-border hover:text-text"><RotateCcw size={12} /></button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const StatusIcon = { ok: CheckCircle2, bad: XCircle, warn: AlertTriangle };
