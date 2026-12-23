import { readFile } from "node:fs/promises";
import path from "node:path";

// Upstream's docs, copied unchanged by scripts/import_upstream.py at the pinned commit.
const DIR = path.join(process.cwd(), "content", "upstream");

export type DocIndex = { commit: string; docs: { slug: string; title: string; upstream_path: string }[] };

export async function docIndex(): Promise<DocIndex> {
  return JSON.parse(await readFile(path.join(DIR, "index.json"), "utf8"));
}

export async function docText(slug: string): Promise<string | null> {
  const index = await docIndex();
  if (!index.docs.some((d) => d.slug === slug)) return null;
  return readFile(path.join(DIR, `${slug}.md`), "utf8");
}

const UPSTREAM = "https://github.com/anthropics/rattle/blob";

// Upstream docs link to files with relative paths. Links to other imported docs stay inside Studio;
// everything else points at the same file on GitHub, at the pinned commit.
export function rewriteLink(href: string, upstreamPath: string, commit: string, slugs: Map<string, string>): string {
  if (/^(https?:|mailto:|#)/.test(href)) return href;
  const [target, hash] = href.split("#");
  const resolved = path.posix.normalize(path.posix.join(path.posix.dirname(upstreamPath), target));
  const slug = slugs.get(resolved);
  if (slug) return `/docs/${slug}${hash ? `#${hash}` : ""}`;
  return `${UPSTREAM}/${commit}/${resolved}${hash ? `#${hash}` : ""}`;
}
