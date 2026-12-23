// Syntax support for the editor.
//
// - AnTT: a Monarch tokenizer that follows upstream's TextMate grammar (antt/editors/antt.tmLanguage.json):
//   the same keywords, comments, holes, operators and type names.
// - Rattle: upstream ships no grammar for .rt files, so this is Rust's syntax plus Rattle's contract words, with
//   the inside of `requires { … }` / `ensures { … }` highlighted as AnTT. It is approximate, and the UI says so.
//
// Neither language has a language server here, so completion is limited to snippets from upstream's guide,
// Unicode symbols, and words already in the file.

import type * as Monaco from "monaco-editor";

type MonacoApi = typeof Monaco;

const ANTT_KEYWORDS = [
  "data", "record", "where", "module", "mutual", "deriving", "use", "mod", "pub", "package", "unfoldable", "abbrev",
  "axiom", "unfold", "open", "unfolding", "ruleset", "let", "in", "do", "elim", "as", "infix", "infixl", "infixr",
  "Type", "coe", "fcoe", "tcoe", "hcom", "com", "instance", "instances", "from", "pattern",
];

const RUST_KEYWORDS = [
  "as", "async", "await", "break", "const", "continue", "crate", "dyn", "else", "enum", "extern", "false", "fn", "for",
  "if", "impl", "in", "let", "loop", "match", "mod", "move", "mut", "pub", "ref", "return", "self", "Self", "static",
  "struct", "super", "trait", "true", "type", "unsafe", "use", "where", "while", "asm", "pin",
];
// Words that Rattle adds, from rattle/docs/GUIDE.md and REFERENCE.md.
const RATTLE_KEYWORDS = ["requires", "ensures", "ghost", "panics_only_if"];

// Symbols that contracts and proofs use, typed as \name then Tab/Enter.
export const SYMBOLS: [string, string, string][] = [
  ["equiv", "≡", "equality"],
  ["x", "×", "and / product"],
  ["uplus", "⊎", "or / sum"],
  ["to", "→", "implies / function type"],
  ["mapsto", "↦", "elim arm"],
  ["lambda", "λ", "function"],
  ["N", "ℕ", "natural numbers"],
  ["Z", "ℤ", "integers"],
  ["Q", "ℚ", "rationals"],
  ["R", "ℝ", "reals"],
  ["top", "⊤", "true / unit"],
  ["bot", "⊥", "false / empty"],
  ["{{", "⦃", "instance argument open"],
  ["}}", "⦄", "instance argument close"],
  ["ell", "𝓁", "universe level"],
  ["le", "≤", "less or equal"],
  ["ge", "≥", "greater or equal"],
  ["ne", "≠", "not equal"],
  ["iff", "↔", "if and only if"],
  ["forall", "∀", "for all"],
  ["exists", "∃", "exists"],
  ["neg", "¬", "not"],
  ["lla", "«", "escaped name open"],
  ["rra", "»", "escaped name close"],
];

let registered = false;

export function registerLanguages(monaco: MonacoApi) {
  if (registered) return;
  registered = true;

  monaco.languages.register({ id: "antt", extensions: [".antt"], aliases: ["AnTT"] });
  monaco.languages.setLanguageConfiguration("antt", {
    comments: { lineComment: "--", blockComment: ["{-", "-}"] },
    brackets: [["(", ")"], ["{", "}"], ["[", "]"], ["⦃", "⦄"]],
    autoClosingPairs: [
      { open: "(", close: ")" }, { open: "{", close: "}" }, { open: "[", close: "]" }, { open: '"', close: '"' },
      { open: "⦃", close: "⦄" },
    ],
  });
  monaco.languages.setMonarchTokensProvider("antt", {
    keywords: ANTT_KEYWORDS,
    tokenizer: {
      root: [
        [/\{-/, "comment", "@blockComment"],
        [/(^|[\s(),;{}⦃⦄])--.*$/, "comment"],
        [/\{!|!\}/, "invalid"],
        [/\?[^\s"(),.;@{}«»⦃⦄]*/, "invalid"],
        [/«[^\s"(),.;@{}«»⦃⦄]+»/, "variable"],
        [/"(?:[^"\\\n]|\\.)*"/, "string"],
        [/\b(?:0x[0-9a-fA-F_]+|0o[0-7_]+|0b[01_]+|[0-9][0-9_]*)\b/, "number"],
        [/λ/, "keyword"],
        [/[𝕀𝔽]/, "constant"],
        [/→|×|↦|\|(?!\|)|\.\.|:(?!:)|=(?!=)/, "operator"],
        [/[A-Zℕℤℚℝ][^\s"(),.;@{}«»⦃⦄]*/, "type"],
        [/[a-z_][^\s"(),.;@{}«»⦃⦄]*/, { cases: { "@keywords": "keyword", "@default": "identifier" } }],
        [/[{}()[\]⦃⦄]/, "delimiter.bracket"],
      ],
      blockComment: [
        [/\{-/, "comment", "@push"],
        [/-\}/, "comment", "@pop"],
        [/[^{}-]+/, "comment"],
        [/./, "comment"],
      ],
    },
  } as Monaco.languages.IMonarchLanguage);

  monaco.languages.register({ id: "rattle", extensions: [".rt"], aliases: ["Rattle"] });
  monaco.languages.setLanguageConfiguration("rattle", {
    comments: { lineComment: "//", blockComment: ["/*", "*/"] },
    brackets: [["{", "}"], ["[", "]"], ["(", ")"]],
    autoClosingPairs: [
      { open: "{", close: "}" }, { open: "[", close: "]" }, { open: "(", close: ")" }, { open: '"', close: '"', notIn: ["string"] },
    ],
    surroundingPairs: [{ open: "{", close: "}" }, { open: "[", close: "]" }, { open: "(", close: ")" }, { open: '"', close: '"' }],
    indentationRules: { increaseIndentPattern: /^.*\{[^}"']*$/, decreaseIndentPattern: /^\s*\}/ },
  });
  monaco.languages.setMonarchTokensProvider("rattle", {
    keywords: [...RUST_KEYWORDS, ...RATTLE_KEYWORDS],
    contractWords: RATTLE_KEYWORDS,
    anttKeywords: ANTT_KEYWORDS,
    typeKeywords: ["bool", "char", "str", "u8", "u16", "u32", "u64", "u128", "usize", "i8", "i16", "i32", "i64", "i128", "isize", "f32", "f64"],
    tokenizer: {
      root: [
        [/#!?\[[^\]]*\]/, "annotation"],
        [/\b(requires|ensures|panics_only_if)(\s*)(\w*)(\s*)(\{)/, ["keyword", "", "identifier", "", { token: "delimiter.bracket", next: "@contract" }]],
        [/\bghost(\s*)(\{)/, ["keyword", { token: "delimiter.bracket", next: "@contract" }]],
        [/\bprove!(\s*)(\{)/, ["keyword", { token: "delimiter.bracket", next: "@contract" }]],
        [/[a-z_][\w]*!/, "keyword"],
        [/[A-Z][\w]*/, "type"],
        [/[a-z_]\w*/, { cases: { "@typeKeywords": "type", "@keywords": "keyword", "@default": "identifier" } }],
        { include: "@whitespace" },
        [/"/, "string", "@string"],
        [/b?'(?:[^'\\]|\\.)'/, "string"],
        [/\b\d[\d_]*(\.\d[\d_]*)?([eE][+-]?\d+)?(u8|u16|u32|u64|u128|usize|i8|i16|i32|i64|i128|isize|f32|f64)?\b/, "number"],
        [/0x[0-9a-fA-F_]+/, "number"],
        [/[{}()[\]]/, "delimiter.bracket"],
        [/[=><!~?:&|+\-*/^%]+/, "operator"],
      ],
      // The inside of a contract clause is an AnTT proposition.
      contract: [
        [/\{/, "delimiter.bracket", "@push"],
        [/\}/, "delimiter.bracket", "@pop"],
        [/--.*$/, "comment"],
        [/λ|≡|×|⊎|→|↦|≤|≥|<ℤ|≠|¬|⊤|⊥/, "operator"],
        [/\b\d[\d_]*\b/, "number"],
        [/[A-Zℕℤℚℝ][\w.\-]*/, "type"],
        [/\b(result|old|new|now|specs|types|known)\b/, "variable.predefined"],
        [/[a-z_][\w\-]*/, { cases: { "@anttKeywords": "keyword", "@default": "identifier" } }],
        [/\s+/, ""],
        [/./, ""],
      ],
      string: [
        [/[^\\"]+/, "string"],
        [/\\./, "string.escape"],
        [/"/, "string", "@pop"],
      ],
      whitespace: [
        [/[ \t\r\n]+/, ""],
        [/\/\*/, "comment", "@comment"],
        [/\/\/.*$/, "comment"],
      ],
      comment: [
        [/[^/*]+/, "comment"],
        [/\/\*/, "comment", "@push"],
        [/\*\//, "comment", "@pop"],
        [/[/*]/, "comment"],
      ],
    },
  } as Monaco.languages.IMonarchLanguage);

  const symbolItems = (monaco: MonacoApi, model: Monaco.editor.ITextModel, position: Monaco.Position) => {
    const line = model.getLineContent(position.lineNumber).slice(0, position.column - 1);
    const match = line.match(/\\([^\s\\]*)$/);
    if (!match) return [];
    const range = new monaco.Range(position.lineNumber, position.column - match[0].length, position.lineNumber, position.column);
    return SYMBOLS.filter(([name]) => name.startsWith(match[1])).map(([name, symbol, meaning]) => ({
      label: `\\${name}  ${symbol}`,
      kind: monaco.languages.CompletionItemKind.Text,
      insertText: symbol,
      filterText: `\\${name}`,
      detail: meaning,
      range,
    }));
  };

  const snippet = (monaco: MonacoApi, label: string, insertText: string, detail: string, range: Monaco.IRange) => ({
    label,
    kind: monaco.languages.CompletionItemKind.Snippet,
    insertText,
    insertTextRules: monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
    detail,
    range,
  });

  monaco.languages.registerCompletionItemProvider("rattle", {
    triggerCharacters: ["\\", "#"],
    provideCompletionItems(model, position) {
      const symbols = symbolItems(monaco, model, position);
      if (symbols.length) return { suggestions: symbols };
      const word = model.getWordUntilPosition(position);
      const range = { startLineNumber: position.lineNumber, endLineNumber: position.lineNumber, startColumn: word.startColumn, endColumn: word.endColumn };
      return {
        suggestions: [
          snippet(monaco, "requires", "requires { ${1:proposition} }", "a precondition each verified caller must prove (AnTT)", range),
          snippet(monaco, "ensures", "ensures { ${1:result ≡ ?} }", "a postcondition that holds if the function returns (AnTT)", range),
          snippet(monaco, "prove!", "prove! { ${1:fact} };", "state a fact once for later goals (known.prove)", range),
          snippet(monaco, "ghost field", "ghost ${1:name}: { ${2:proposition} },", "an invariant field that exists only in proofs", range),
          snippet(monaco, "#[total]", "#[total]", "doesn't panic, and terminates if no thread is starved", range),
          snippet(monaco, "#[never_panics]", "#[never_panics]", "the function doesn't panic", range),
          snippet(monaco, "#[unconfined]", "#[unconfined]", "may exit and do any IO, such as println!", range),
          snippet(monaco, "#[partial]", "#[partial]", "opts a function out of #![total]", range),
          snippet(monaco, "#![dialect(Rust)]", "#![dialect(Rust)]", "the Rust dialect: memory-safety proofs without contracts", range),
          snippet(monaco, "#[derive(Drop)]", "#[derive(Drop)]", "make a type affine (types are linear by default)", range),
        ],
      };
    },
  });

  monaco.languages.registerCompletionItemProvider("antt", {
    triggerCharacters: ["\\"],
    provideCompletionItems(model, position) {
      const symbols = symbolItems(monaco, model, position);
      if (symbols.length) return { suggestions: symbols };
      const word = model.getWordUntilPosition(position);
      const range = { startLineNumber: position.lineNumber, endLineNumber: position.lineNumber, startColumn: word.startColumn, endColumn: word.endColumn };
      return {
        suggestions: [
          snippet(monaco, "proof file header",
            "from RattleGenerated.Prelude use ThisTarget\nmod ${1:proofs} ⦃this_target : ThisTarget⦄ where\n\nuse Rattle.${2:crate}.crate.needs as needs\n$0",
            "the two lines proof files start with (guide: Proofs)", range),
          snippet(monaco, "default tactic", "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic",
            "try the default tactic on every goal you haven't proven (guide)", range),
          snippet(monaco, "abbrev pub", "abbrev pub ${1:name} : ${2:ℕ → ℕ}\n${1:name} ${3:x} = ${4:x}", "a definition proofs can see through", range),
          snippet(monaco, "from … use", "from ${1:Prim.Native.Nat} use ${2:ℕ}", "import names", range),
          snippet(monaco, "elim", "elim ${1:known.x} [ ${2:inl way} ↦ ${3:grind_qf} | ${4:inr way} ↦ ${5:grind_qf} ]", "case analysis", range),
        ],
      };
    },
  });
}

export function defineThemes(monaco: MonacoApi) {
  monaco.editor.defineTheme("rattle-dark", {
    base: "vs-dark",
    inherit: true,
    rules: [
      { token: "keyword", foreground: "fb8a4c" },
      { token: "type", foreground: "7cc7d6" },
      { token: "annotation", foreground: "c4a7e7" },
      { token: "operator", foreground: "e8c27a" },
      { token: "variable.predefined", foreground: "9ccfd8" },
      { token: "invalid", foreground: "f87171", fontStyle: "underline" },
      { token: "comment", foreground: "6e6a63", fontStyle: "italic" },
    ],
    colors: { "editor.background": "#131416", "editor.lineHighlightBackground": "#1b1c20", "editorGutter.background": "#131416" },
  });
  monaco.editor.defineTheme("rattle-light", {
    base: "vs",
    inherit: true,
    rules: [
      { token: "keyword", foreground: "c2410c" },
      { token: "type", foreground: "0e7490" },
      { token: "annotation", foreground: "7c3aed" },
      { token: "operator", foreground: "a16207" },
      { token: "variable.predefined", foreground: "0369a1" },
      { token: "invalid", foreground: "b91c1c", fontStyle: "underline" },
      { token: "comment", foreground: "8a8780", fontStyle: "italic" },
    ],
    colors: { "editor.background": "#ffffff" },
  });
}

export function languageFor(path: string): string {
  if (path.endsWith(".rt")) return "rattle";
  if (path.endsWith(".rs")) return "rust";
  if (path.endsWith(".antt")) return "antt";
  if (path.endsWith(".md")) return "markdown";
  if (path.endsWith(".bazel") || path.endsWith(".bzl")) return "python";
  return "plaintext";
}

// Finds `path:line[:column]` references to project files in a log, to mark them in the editor.
const LOCATION = /((?:src|specs|proofs|lemmas)\/[\w./-]+\.(?:rt|rs|antt)):(\d+)(?::(\d+))?/;

export type LogMarker = { path: string; line: number; column: number; message: string; severity: "error" | "warning" };

export function markersFromLog(lines: string[]): LogMarker[] {
  const markers: LogMarker[] = [];
  for (let i = 0; i < lines.length && markers.length < 500; i++) {
    const match = lines[i].match(LOCATION);
    if (!match) continue;
    const previous = i > 0 ? lines[i - 1] : "";
    const message = /error|warning|open|goal/i.test(lines[i]) ? lines[i] : `${previous}\n${lines[i]}`.trim();
    markers.push({
      path: match[1],
      line: Number(match[2]),
      column: match[3] ? Number(match[3]) : 1,
      message: message.slice(0, 2000),
      severity: /warning/i.test(message) && !/error/i.test(message) ? "warning" : "error",
    });
  }
  return markers;
}
