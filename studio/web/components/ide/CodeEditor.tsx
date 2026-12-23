"use client";

import Editor, { loader, type OnMount } from "@monaco-editor/react";
import type * as Monaco from "monaco-editor";
import { useEffect, useRef } from "react";
import { defineThemes, registerLanguages } from "@/lib/monaco-languages";
import { useTheme } from "@/lib/theme";

// Monaco is served from this site (scripts/copy-monaco.mjs copies it into public/ on install).
// NEXT_PUBLIC_MONACO_VS_PATH can point somewhere else, such as a CDN.
loader.config({ paths: { vs: process.env.NEXT_PUBLIC_MONACO_VS_PATH ?? "/monaco/vs" } });

export type EditorHandle = {
  editor: Monaco.editor.IStandaloneCodeEditor;
  monaco: typeof Monaco;
};

type Props = {
  path: string;
  value: string;
  language: string;
  readOnly?: boolean;
  onChange: (value: string) => void;
  onReady: (handle: EditorHandle) => void;
  onSaveShortcut: () => void;
  onBuildShortcut: () => void;
};

export function CodeEditor({ path, value, language, readOnly, onChange, onReady, onSaveShortcut, onBuildShortcut }: Props) {
  const { theme } = useTheme();
  const shortcuts = useRef({ onSaveShortcut, onBuildShortcut });
  shortcuts.current = { onSaveShortcut, onBuildShortcut };

  const handleMount: OnMount = (editor, monaco) => {
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => shortcuts.current.onSaveShortcut());
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyB, () => shortcuts.current.onBuildShortcut());
    onReady({ editor, monaco: monaco as unknown as typeof Monaco });
  };

  useEffect(() => {
    void loader.init().then((monaco) => monaco.editor.setTheme(theme === "dark" ? "rattle-dark" : "rattle-light"));
  }, [theme]);

  return (
    <Editor
      path={`file:///${path}`}
      value={value}
      language={language}
      theme={theme === "dark" ? "rattle-dark" : "rattle-light"}
      beforeMount={(monaco) => {
        registerLanguages(monaco as unknown as typeof Monaco);
        defineThemes(monaco as unknown as typeof Monaco);
      }}
      onMount={handleMount}
      onChange={(next) => onChange(next ?? "")}
      loading={<div className="p-4 text-sm text-muted">Loading the editor…</div>}
      options={{
        readOnly,
        fontSize: 13.5,
        fontFamily: 'ui-monospace, "JetBrains Mono", "SFMono-Regular", Menlo, Consolas, monospace',
        fontLigatures: false,
        minimap: { enabled: true, scale: 1 },
        lineNumbers: "on",
        folding: true,
        renderWhitespace: "selection",
        scrollBeyondLastLine: false,
        smoothScrolling: true,
        tabSize: 4,
        wordBasedSuggestions: "currentDocument",
        quickSuggestions: { other: true, comments: false, strings: false },
        automaticLayout: true,
        unicodeHighlight: { ambiguousCharacters: false, invisibleCharacters: true },
        padding: { top: 8 },
      }}
    />
  );
}
