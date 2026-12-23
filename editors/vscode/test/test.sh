#!/usr/bin/env bash
# test.sh: checks the extension's files and its package. With RATTLE_LITEWAIT_BIN and RATTLE_LITEWAIT_HOME set, it also runs the
# extension's code against a stand-in for VS Code's API and the real language server. VS Code itself isn't run.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
failed=0
check() { local what=$1; shift; if "$@" >"$T/out" 2>&1; then echo "ok   $what"; else echo "FAIL $what"; sed 's/^/       /' "$T/out"; failed=1; fi; }

for file in extension.js client.js test/run.js; do check "$file is JavaScript" node --check "$file"; done
check "every .json file is JSON, and package.json names only files that exist" node -e '
  const fs = require("fs"), path = require("path");
  for (const dir of [".", "syntaxes", "snippets"]) for (const it of fs.readdirSync(dir)) if (it.endsWith(".json")) JSON.parse(fs.readFileSync(path.join(dir, it), "utf8"));
  const { main, contributes: c, dependencies } = require(path.resolve("package.json"));
  for (const it of [main, ...c.languages.map((l) => l.configuration), ...c.grammars.map((g) => g.path), ...c.snippets.map((s) => s.path)]) fs.accessSync(it);
  for (const g of c.grammars) if (require(path.resolve(g.path)).scopeName !== g.scopeName) throw new Error(g.path);
  if (dependencies) throw new Error("the extension has to have no dependencies");'
check "the package is made" python3 -I pack.py "$T/one.vsix"
check "  the same each time" bash -c 'python3 -I pack.py "$1/two.vsix" && cmp "$1/one.vsix" "$1/two.vsix"' _ "$T"
check "  with a manifest that is XML and names its files" python3 -I -c '
import sys, zipfile, xml.etree.ElementTree as tree
archive = zipfile.ZipFile(sys.argv[1]); names = set(archive.namelist())
assert archive.testzip() is None
tree.fromstring(archive.read("[Content_Types].xml"))
assets = [it.get("Path") for it in tree.fromstring(archive.read("extension.vsixmanifest")).iter() if it.tag.endswith("}Asset")]
assert assets and set(assets) <= names, assets
assert "extension/extension.js" in names and "extension/NOTICE" in names' "$T/one.vsix"
if [ -n "${RATTLE_LITEWAIT_BIN:-}" ] && [ -n "${RATTLE_LITEWAIT_HOME:-}" ]; then
  mkdir "$T/work"
  node test/run.js "$T/work" || failed=1
else
  echo "skipped: set RATTLE_LITEWAIT_BIN and RATTLE_LITEWAIT_HOME to run the extension with the real server"
fi
exit $failed
