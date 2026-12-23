"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { AuthCard } from "@/components/AuthCard";
import { Notice, Spinner } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function Verify() {
  const token = useSearchParams().get("token") ?? "";
  const { refresh } = useAuth();
  const [state, setState] = useState<{ status: "working" | "ok" | "bad"; message?: string }>({ status: "working" });
  const sent = useRef(false);

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    if (!token) {
      setState({ status: "bad", message: "This link has no token in it." });
      return;
    }
    api("/api/auth/verify-email", { method: "POST", json: { token } })
      .then(() => {
        setState({ status: "ok" });
        void refresh();
      })
      .catch((err) => setState({ status: "bad", message: errorMessage(err) }));
  }, [token, refresh]);

  return (
    <AuthCard title="Verify your email">
      {state.status === "working" && <Spinner label="Checking your link…" />}
      {state.status === "ok" && (
        <Notice tone="ok">
          Your email is verified. <Link className="underline" href="/dashboard">Go to your projects</Link>.
        </Notice>
      )}
      {state.status === "bad" && <Notice tone="bad">{state.message}</Notice>}
    </AuthCard>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense>
      <Verify />
    </Suspense>
  );
}
