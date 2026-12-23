import { Badge } from "../ui";
import type { Build } from "@/lib/types";

export function buildLabel(build: Build): { tone: "info" | "ok" | "bad" | "warn"; text: string } {
  if (build.status === "queued") return { tone: "info", text: "queued" };
  if (build.status === "running") return { tone: "info", text: build.mode === "run" ? "running" : "building…" };
  if (build.status === "cancelled") return { tone: "info", text: "cancelled" };
  if (build.status === "timed_out") return { tone: "bad", text: "timed out" };
  if (build.status === "error") return { tone: "bad", text: "worker error" };
  if (build.mode === "verified") {
    return build.verdict === "passed" ? { tone: "ok", text: "verified" } : { tone: "bad", text: "not verified" };
  }
  if (build.mode === "unproved") {
    return build.status === "succeeded" ? { tone: "warn", text: "built, UNPROVED" } : { tone: "bad", text: "build failed" };
  }
  return build.status === "succeeded" ? { tone: "ok", text: `exit ${build.exit_code}` } : { tone: "bad", text: `exit ${build.exit_code ?? "?"}` };
}

export function BuildBadge({ build }: { build: Build }) {
  const { tone, text } = buildLabel(build);
  return <Badge tone={tone}>{text}</Badge>;
}
