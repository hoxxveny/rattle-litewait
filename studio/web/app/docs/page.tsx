import Link from "next/link";
import { AppHeader } from "@/components/AppHeader";
import { docIndex } from "@/lib/docs";

export const dynamic = "force-static";

export default async function DocsIndex() {
  const index = await docIndex();
  return (
    <div className="min-h-screen">
      <AppHeader />
      <main className="mx-auto max-w-3xl px-4 py-10">
        <h1 className="text-2xl font-semibold">Rattle documentation</h1>
        <p className="mt-2 text-muted">
          Upstream&apos;s own documents from{" "}
          <a className="text-accent underline" href={`https://github.com/anthropics/rattle/tree/${index.commit}`}>anthropics/rattle</a> at
          commit <span className="font-mono">{index.commit.slice(0, 12)}</span>, unchanged. Copyright 2026 Anthropic PBC, Apache License 2.0.
        </p>
        <div className="mt-6 divide-y divide-border rounded-lg border border-border bg-panel">
          {index.docs.map((doc) => (
            <Link key={doc.slug} href={`/docs/${doc.slug}`} className="flex items-center justify-between px-4 py-3 hover:bg-panel-2">
              <span className="font-medium">{doc.title}</span>
              <span className="font-mono text-xs text-muted">{doc.upstream_path}</span>
            </Link>
          ))}
        </div>
      </main>
    </div>
  );
}
