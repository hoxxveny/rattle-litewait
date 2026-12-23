"use client";

import clsx from "clsx";
import { ChevronDown, ChevronRight, FilePlus, FileText, Folder, FolderPlus, Lock, Pencil, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import type { FileEntry } from "@/lib/types";

type Node = { name: string; path: string; kind: "file" | "dir"; children: Node[] };

function buildTree(files: FileEntry[]): Node[] {
  const root: Node = { name: "", path: "", kind: "dir", children: [] };
  const sorted = [...files].sort((a, b) => a.path.localeCompare(b.path));
  for (const file of sorted) {
    const parts = file.path.split("/");
    let node = root;
    parts.forEach((part, index) => {
      const path = parts.slice(0, index + 1).join("/");
      const isLast = index === parts.length - 1;
      let child = node.children.find((c) => c.name === part);
      if (!child) {
        child = { name: part, path, kind: isLast ? file.kind : "dir", children: [] };
        node.children.push(child);
      }
      node = child;
    });
  }
  const order = (nodes: Node[]) => {
    nodes.sort((a, b) => (a.kind === b.kind ? a.name.localeCompare(b.name) : a.kind === "dir" ? -1 : 1));
    nodes.forEach((n) => order(n.children));
  };
  order(root.children);
  return root.children;
}

const FOLDER_HINTS: Record<string, string> = {
  src: "code (.rt, .rs)",
  specs: "definitions contracts use (.antt)",
  proofs: "proofs (.antt)",
  lemmas: "proofs other crates can import (.antt)",
};

type Props = {
  files: FileEntry[];
  generated: string[];
  activePath: string | null;
  dirtyPaths: Set<string>;
  onOpen: (path: string, readOnly?: boolean) => void;
  onNewFile: (folder: string) => void;
  onNewFolder: (folder: string) => void;
  onRename: (path: string) => void;
  onDelete: (path: string, kind: "file" | "dir") => void;
};

export function FileTree({ files, generated, activePath, dirtyPaths, onOpen, onNewFile, onNewFolder, onRename, onDelete }: Props) {
  const tree = useMemo(() => buildTree(files), [files]);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());

  const toggle = (path: string) => {
    const next = new Set(collapsed);
    if (next.has(path)) next.delete(path);
    else next.add(path);
    setCollapsed(next);
  };

  const render = (nodes: Node[], depth: number) =>
    nodes.map((node) => (
      <div key={node.path}>
        <div
          className={clsx(
            "group flex h-7 cursor-pointer items-center gap-1 pr-1 text-[13px]",
            activePath === node.path ? "bg-accent-soft text-text" : "text-text/85 hover:bg-panel-2",
          )}
          style={{ paddingLeft: 8 + depth * 12 }}
          onClick={() => (node.kind === "dir" ? toggle(node.path) : onOpen(node.path))}
          title={depth === 0 && FOLDER_HINTS[node.name] ? `${node.name}/: ${FOLDER_HINTS[node.name]}` : node.path}
        >
          {node.kind === "dir" ? (
            <>
              {collapsed.has(node.path) ? <ChevronRight size={13} className="text-muted" /> : <ChevronDown size={13} className="text-muted" />}
              <Folder size={14} className="text-accent/80" />
            </>
          ) : (
            <>
              <span className="w-[13px]" />
              <FileText size={14} className="text-muted" />
            </>
          )}
          <span className="truncate">{node.name}</span>
          {dirtyPaths.has(node.path) && <span className="ml-1 h-1.5 w-1.5 rounded-full bg-accent" title="unsaved" />}
          <span className="ml-auto hidden items-center gap-0.5 group-hover:flex">
            {node.kind === "dir" && (
              <>
                <IconButton title="New file here" onClick={() => onNewFile(node.path)}><FilePlus size={13} /></IconButton>
                <IconButton title="New folder here" onClick={() => onNewFolder(node.path)}><FolderPlus size={13} /></IconButton>
              </>
            )}
            <IconButton title="Rename" onClick={() => onRename(node.path)}><Pencil size={12} /></IconButton>
            <IconButton title="Delete" onClick={() => onDelete(node.path, node.kind)}><Trash2 size={12} /></IconButton>
          </span>
        </div>
        {node.kind === "dir" && !collapsed.has(node.path) && render(node.children, depth + 1)}
      </div>
    ));

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-8 items-center px-3 text-[11px] font-semibold uppercase tracking-wide text-muted">
        Explorer
        <span className="ml-auto flex gap-0.5">
          <IconButton title="New file" onClick={() => onNewFile("src")}><FilePlus size={14} /></IconButton>
          <IconButton title="New folder" onClick={() => onNewFolder("")}><FolderPlus size={14} /></IconButton>
        </span>
      </div>
      <div className="flex-1 overflow-auto pb-2 scroll-thin">
        {render(tree, 0)}
        {generated.length > 0 && (
          <div className="mt-3">
            <div className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-muted" title="Studio writes these from the project's settings. Upstream warns that a hostile build file can make any claim pass, so they aren't editable.">
              Generated (read-only)
            </div>
            {generated.map((name) => (
              <div key={name} onClick={() => onOpen(`generated/${name}`, true)}
                className={clsx("flex h-7 cursor-pointer items-center gap-1.5 pl-[29px] text-[13px] text-muted hover:bg-panel-2",
                  activePath === `generated/${name}` && "bg-accent-soft text-text")}>
                <Lock size={12} /> {name}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function IconButton({ title, onClick, children }: { title: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
      className="rounded p-0.5 text-muted hover:bg-border hover:text-text"
    >
      {children}
    </button>
  );
}
