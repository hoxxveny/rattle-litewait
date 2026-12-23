// Copies Monaco's prebuilt files into public/, so the editor loads from this site instead of a CDN.
import { cpSync, existsSync, rmSync } from "node:fs";

const source = "node_modules/monaco-editor/min/vs";
const target = "public/monaco/vs";
if (!existsSync(source)) {
  console.warn(`copy-monaco: ${source} is missing; the editor will fall back to the CDN`);
  process.exit(0);
}
rmSync(target, { recursive: true, force: true });
cpSync(source, target, { recursive: true });
console.log(`copy-monaco: copied Monaco to ${target}`);
