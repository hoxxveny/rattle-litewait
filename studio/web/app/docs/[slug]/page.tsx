import Link from "next/link";
import { notFound } from "next/navigation";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AppHeader } from "@/components/AppHeader";
import { docIndex, docText, rewriteLink } from "@/lib/docs";

export const dynamicParams = false;

export async function generateStaticParams() {
  const index = await docIndex();
  return index.docs.map((doc) => ({ slug: doc.slug }));
}

function slugify(text: string): string {
  return text.toLowerCase().replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "-");
}

function textOf(children: React.ReactNode): string {
  if (typeof children === "string") return children;
  if (Array.isArray(children)) return children.map(textOf).join("");
  if (children && typeof children === "object" && "props" in children) {
    return textOf((children as { props: { children?: React.ReactNode } }).props.children);
  }
  return "";
}

export default async function DocPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const [index, text] = await Promise.all([docIndex(), docText(slug)]);
  if (text === null) notFound();
  const doc = index.docs.find((d) => d.slug === slug)!;
  const slugs = new Map(index.docs.map((d) => [d.upstream_path, d.slug]));
  const heading = (Tag: "h1" | "h2" | "h3") =>
    function Heading({ children }: { children?: React.ReactNode }) {
      return <Tag id={slugify(textOf(children))}>{children}</Tag>;
    };

  return (
    <div className="min-h-screen">
      <AppHeader />
      <div className="mx-auto flex max-w-6xl gap-8 px-4 py-8">
        <nav className="hidden w-52 shrink-0 lg:block">
          <div className="sticky top-20 space-y-0.5 text-sm">
            {index.docs.map((d) => (
              <Link key={d.slug} href={`/docs/${d.slug}`}
                className={`block rounded px-2 py-1 ${d.slug === slug ? "bg-accent-soft text-text" : "text-muted hover:text-text"}`}>
                {d.title}
              </Link>
            ))}
          </div>
        </nav>
        <article className="prose prose-sm min-w-0 max-w-none flex-1 dark:prose-invert prose-pre:bg-panel-2 prose-pre:text-text prose-code:before:content-none prose-code:after:content-none prose-a:text-accent sm:prose-base">
          <p className="not-prose mb-6 rounded-md border border-border bg-panel px-3 py-2 text-xs text-muted">
            From <a className="text-accent underline" href={`https://github.com/anthropics/rattle/blob/${index.commit}/${doc.upstream_path}`}>{doc.upstream_path}</a> at
            commit {index.commit.slice(0, 12)}. Copyright 2026 Anthropic PBC, Apache License 2.0.
          </p>
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            components={{
              h1: heading("h1"),
              h2: heading("h2"),
              h3: heading("h3"),
              a: ({ href, children }) => (
                <a href={href ? rewriteLink(href, doc.upstream_path, index.commit, slugs) : undefined}>{children}</a>
              ),
            }}
          >
            {text}
          </ReactMarkdown>
        </article>
      </div>
    </div>
  );
}
