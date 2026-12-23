import Link from "next/link";
import { AppHeader } from "@/components/AppHeader";

const steps = [
  ["Write", "Rattle code in a real editor, with contracts in requires/ensures clauses and proofs in AnTT."],
  ["Build", "Press BUILD. Your project goes to a remote Linux worker that runs the genuine Rattle compiler."],
  ["Verify", "Verified builds are the default: the build fails unless every proof checks. You see the real compiler output, live."],
  ["Run", "Run the executable in a sandbox and download it, its verdict's axioms and the full log."],
];

export default function Home() {
  return (
    <div className="min-h-screen">
      <AppHeader />
      <main className="mx-auto max-w-6xl px-4">
        <section className="py-20">
          <p className="mb-4 inline-block rounded-full border border-border px-3 py-1 text-xs text-muted">
            Runs Anthropic&apos;s Rattle research preview · pinned upstream commit
          </p>
          <h1 className="max-w-3xl text-4xl font-semibold leading-tight tracking-tight sm:text-5xl">
            Write and verify Rattle programs from any laptop.
          </h1>
          <p className="mt-5 max-w-2xl text-lg text-muted">
            The Rattle compiler needs 16 GiB of memory to run and 32 GiB to build. Rattle Studio runs it on remote
            servers, so all you need is a browser.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link href="/register" className="rounded-md bg-accent px-5 py-2.5 font-medium text-white hover:brightness-110">
              Create an account
            </Link>
            <Link href="/docs/guide" className="rounded-md border border-border bg-panel px-5 py-2.5 font-medium hover:bg-panel-2">
              Read the Rattle guide
            </Link>
          </div>
        </section>

        <section className="grid gap-4 pb-16 sm:grid-cols-2 lg:grid-cols-4">
          {steps.map(([title, text], index) => (
            <div key={title} className="rounded-lg border border-border bg-panel p-5">
              <div className="mb-2 text-xs font-medium text-accent">0{index + 1}</div>
              <h3 className="mb-1 font-semibold">{title}</h3>
              <p className="text-sm text-muted">{text}</p>
            </div>
          ))}
        </section>

        <section className="mb-20 rounded-lg border border-border bg-panel p-6 text-sm text-muted">
          <h2 className="mb-2 text-base font-semibold text-text">What to know first</h2>
          <ul className="list-disc space-y-1.5 pl-5">
            <li>
              Rattle is a research preview from Anthropic. Its README says it is not security audited and is not
              maintained. Studio uses it unchanged.
            </li>
            <li>
              Proofs are only as good as your contracts: a verified build means the toolchain checked every proof
              against the contracts you wrote. Read the <Link className="text-accent underline" href="/docs/threat-model">threat model</Link>.
            </li>
            <li>Unproved builds are available as an explicit opt-in. Rattle makes no guarantees for them.</li>
            <li>Rattle targets x86-64 Linux only, so downloaded executables run there.</li>
          </ul>
        </section>
      </main>
    </div>
  );
}
