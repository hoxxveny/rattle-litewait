"use client";

import clsx from "clsx";
import { BookOpen, Cpu, ExternalLink, Info, SlidersHorizontal } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge, Button, Input, Notice } from "../ui";
import { api, errorMessage } from "@/lib/api";
import { SYMBOLS } from "@/lib/monaco-languages";
import type { Project, ToolchainInfo } from "@/lib/types";

export type RightTab = "docs" | "settings" | "compiler" | "symbol";

const DOCS = [
  ["guide", "A guide to Rattle"],
  ["reference", "Reference"],
  ["errors", "Messages and open goals"],
  ["by-hand", "Handwritten proofs"],
  ["antt-primer", "AnTT primer"],
  ["macros", "Macros"],
  ["threat-model", "Threat model"],
  ["first-programs", "About the first programs"],
];

type Props = {
  tab: RightTab;
  setTab: (tab: RightTab) => void;
  project: Project;
  onProjectChange: (project: Project) => void;
  toolchains: ToolchainInfo | null;
  word: string;
  language: string;
};

export function RightPanel({ tab, setTab, project, onProjectChange, toolchains, word, language }: Props) {
  const tabs: [RightTab, React.ReactNode, string][] = [
    ["docs", <BookOpen key="d" size={15} />, "Documentation"],
    ["settings", <SlidersHorizontal key="s" size={15} />, "Project settings"],
    ["compiler", <Cpu key="c" size={15} />, "Compiler status"],
    ["symbol", <Info key="i" size={15} />, "Symbol information"],
  ];
  return (
    <div className="flex h-full flex-col bg-panel">
      <div className="flex h-8 shrink-0 items-center gap-0.5 border-b border-border px-1.5">
        {tabs.map(([name, icon, title]) => (
          <button key={name} title={title} onClick={() => setTab(name)}
            className={clsx("flex h-7 items-center gap-1 rounded px-2 text-xs", tab === name ? "bg-panel-2 text-text" : "text-muted hover:text-text")}>
            {icon}
          </button>
        ))}
        <span className="ml-auto pr-1 text-xs font-medium text-muted">{tabs.find((t) => t[0] === tab)?.[2]}</span>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-3 text-sm scroll-thin">
        {tab === "docs" && <DocsTab />}
        {tab === "settings" && <SettingsTab project={project} onProjectChange={onProjectChange} toolchains={toolchains} />}
        {tab === "compiler" && <CompilerTab toolchains={toolchains} project={project} />}
        {tab === "symbol" && <SymbolTab word={word} language={language} />}
      </div>
    </div>
  );
}

function DocsTab() {
  return (
    <div className="space-y-4">
      <div>
        <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Upstream documentation</div>
        {DOCS.map(([slug, title]) => (
          <a key={slug} href={`/docs/${slug}`} target="_blank" className="flex items-center gap-1.5 rounded px-1.5 py-1 hover:bg-panel-2">
            {title} <ExternalLink size={11} className="text-muted" />
          </a>
        ))}
      </div>
      <div>
        <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Contracts at a glance</div>
        <table className="w-full text-xs">
          <tbody className="[&_td]:border-t [&_td]:border-border [&_td]:py-1 [&_td]:align-top">
            <tr><td className="pr-2 font-mono">requires {"{ P }"}</td><td>Each verified caller proves P. Not checked at run time.</td></tr>
            <tr><td className="pr-2 font-mono">ensures {"{ Q }"}</td><td>Q holds if the function returns.</td></tr>
            <tr><td className="pr-2 font-mono">#[never_panics]</td><td>Doesn&apos;t panic.</td></tr>
            <tr><td className="pr-2 font-mono">#[total]</td><td>Doesn&apos;t panic, and terminates if no thread is starved.</td></tr>
            <tr><td className="pr-2 font-mono">#[unconfined]</td><td>May exit and do any IO, like println!.</td></tr>
            <tr><td className="pr-2 font-mono">x.now / old / new</td><td>What a &amp; or &amp;mut points to now, before, and when the borrow ends.</td></tr>
          </tbody>
        </table>
        <p className="mt-1.5 text-xs text-muted">Summarised from upstream&apos;s guide; the guide has the exact rules.</p>
      </div>
      <div>
        <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">Typing symbols</div>
        <p className="mb-1 text-xs text-muted">Type a backslash and a name, then pick from the list.</p>
        <div className="grid grid-cols-2 gap-x-2 text-xs">
          {SYMBOLS.slice(0, 14).map(([name, symbol]) => (
            <div key={name} className="flex justify-between border-t border-border py-0.5 font-mono"><span className="text-muted">\{name}</span><span>{symbol}</span></div>
          ))}
        </div>
      </div>
    </div>
  );
}

function SettingsTab({ project, onProjectChange, toolchains }: { project: Project; onProjectChange: (p: Project) => void; toolchains: ToolchainInfo | null }) {
  const [name, setName] = useState(project.name);
  const [crate, setCrate] = useState(project.crate_name);
  const [settings, setSettings] = useState(project.settings);
  const [toolchain, setToolchain] = useState(project.toolchain_version ?? "");
  const [message, setMessage] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setName(project.name);
    setCrate(project.crate_name);
    setSettings(project.settings);
    setToolchain(project.toolchain_version ?? "");
  }, [project]);

  const toggleList = (key: "deps" | "axioms", value: string) => {
    const list = settings[key];
    setSettings({ ...settings, [key]: list.includes(value) ? list.filter((v) => v !== value) : [...list, value] });
  };

  async function save() {
    setBusy(true);
    setMessage(null);
    try {
      const updated = await api<Project>(`/api/projects/${project.id}`, {
        method: "PUT",
        json: { name, crate_name: crate, settings, toolchain_version: toolchain },
      });
      onProjectChange(updated);
      setMessage({ tone: "ok", text: "Saved. The generated BUILD.bazel is updated." });
    } catch (err) {
      setMessage({ tone: "bad", text: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <Input label="Project name" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
      <Input label="Crate name" value={crate} onChange={(e) => setCrate(e.target.value)} className="font-mono" hint="Lowercase letters, digits and _." />
      <div className="text-xs text-muted">Kind: <b className="text-text">{project.kind}</b> (root {project.kind === "binary" ? "src/main.rt" : "src/lib.rt"})</div>
      <fieldset>
        <legend className="mb-1 text-sm font-medium">Standard library crates</legend>
        {["std", "os", "alloc", "core"].map((dep) => (
          <label key={dep} className="mr-3 inline-flex items-center gap-1 text-sm">
            <input type="checkbox" checked={settings.deps.includes(dep)} onChange={() => toggleList("deps", dep)} /> <span className="font-mono">{dep}</span>
          </label>
        ))}
      </fieldset>
      {project.kind === "binary" && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={settings.o3} onChange={(e) => setSettings({ ...settings, o3: e.target.checked })} />
          <span><span className="font-mono">o3</span>: an optimized executable (slower to build)</span>
        </label>
      )}
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={settings.const_eval} onChange={(e) => setSettings({ ...settings, const_eval: e.target.checked })} />
        <span><span className="font-mono">const_eval</span>: needed for thread_local! or constants that call into the library</span>
      </label>
      <fieldset>
        <legend className="mb-1 text-sm font-medium">Allowed axioms</legend>
        {[["Prim.Axiom.lem", "excluded middle"], ["Prim.Axiom.ac", "choice"]].map(([axiom, label]) => (
          <label key={axiom} className="flex items-center gap-1.5 text-sm">
            <input type="checkbox" checked={settings.axioms.includes(axiom)} onChange={() => toggleList("axioms", axiom)} />
            <span className="font-mono text-xs">{axiom}</span> <span className="text-muted">({label})</span>
          </label>
        ))}
        <p className="mt-1 text-xs text-muted">Proofs can use no axioms by default. A verdict lists every axiom it relies on.</p>
      </fieldset>
      <label className="block text-sm">
        <span className="mb-1 block font-medium">Toolchain</span>
        <select value={toolchain} onChange={(e) => setToolchain(e.target.value)} className="h-9 w-full rounded-md border border-border bg-panel px-2 text-sm">
          <option value="">Default{toolchains?.default ? ` (${toolchains.default})` : " (none installed)"}</option>
          {toolchains?.toolchains.map((t) => <option key={t.version} value={t.version}>{t.version}</option>)}
        </select>
      </label>
      <Button variant="primary" onClick={save} loading={busy} className="w-full">Save settings</Button>
    </div>
  );
}

function CompilerTab({ toolchains, project }: { toolchains: ToolchainInfo | null; project: Project }) {
  if (!toolchains) return <div className="text-muted">Loading…</div>;
  const chosen = toolchains.toolchains.find((t) => t.version === (project.toolchain_version ?? toolchains.default));
  return (
    <div className="space-y-3">
      {!toolchains.default ? (
        <Notice tone="warn">No Rattle toolchain is installed on this Studio yet. You can edit code, but builds are unavailable until an administrator registers one.</Notice>
      ) : (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between"><span className="text-muted">Toolchain</span><span className="font-mono text-xs">{chosen?.version ?? "–"}</span></div>
          <div className="flex items-center justify-between"><span className="text-muted">Workers online</span>
            {(chosen?.workers_online ?? 0) > 0 ? <Badge tone="ok">{chosen?.workers_online}</Badge> : <Badge tone="warn">none</Badge>}
          </div>
          <div className="flex items-center justify-between"><span className="text-muted">Bazel</span><span className="font-mono text-xs">{chosen?.bazel_version ?? "–"}</span></div>
        </div>
      )}
      <div className="rounded-md border border-border p-2 text-xs">
        <div className="mb-1 text-muted">Upstream source</div>
        <a className="break-all font-mono text-accent hover:underline" target="_blank" rel="noreferrer"
          href={`${toolchains.upstream.repository}/tree/${toolchains.upstream.commit}`}>
          anthropics/rattle@{toolchains.upstream.commit.slice(0, 12)}
        </a>
      </div>
      <div className="text-xs text-muted">
        Builds run the genuine Rattle compiler on remote x86-64 Linux workers, each job in its own short-lived sandbox
        with no network. Verified builds can use up to 8 GiB of memory there, so your machine needs none of it.
      </div>
    </div>
  );
}

function SymbolTab({ word, language }: { word: string; language: string }) {
  return (
    <div className="space-y-2 text-sm">
      <div>Word under the cursor: {word ? <span className="font-mono">{word}</span> : <span className="text-muted">none</span>}</div>
      <Notice>
        Symbol information (types, definitions, references) needs a language server. Upstream has none for Rattle
        {language === "antt" ? ", and its AnTT language server isn't connected to Studio yet" : ""}, so Studio doesn&apos;t guess.
        The compiler&apos;s messages after a build are the source of truth.
      </Notice>
      {word && (
        <a className="text-accent hover:underline" href={`/docs/reference#:~:text=${encodeURIComponent(word)}`} target="_blank">
          Look for “{word}” in the reference
        </a>
      )}
    </div>
  );
}
