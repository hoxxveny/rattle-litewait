"use client";

import { LogOut, Settings, Shield } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { ThemeToggle } from "@/lib/theme";
import { Logo } from "./ui";

export function AppHeader() {
  const { user, signOut } = useAuth();
  const router = useRouter();
  return (
    <header className="sticky top-0 z-20 border-b border-border bg-panel/90 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-6xl items-center gap-4 px-4">
        <Logo />
        <nav className="ml-4 flex items-center gap-1 text-sm">
          {user && (
            <Link href="/dashboard" className="rounded-md px-2.5 py-1.5 text-muted hover:bg-panel-2 hover:text-text">
              Projects
            </Link>
          )}
          <Link href="/docs" className="rounded-md px-2.5 py-1.5 text-muted hover:bg-panel-2 hover:text-text">
            Docs
          </Link>
          {user?.role === "admin" && (
            <Link href="/admin" className="flex items-center gap-1 rounded-md px-2.5 py-1.5 text-muted hover:bg-panel-2 hover:text-text">
              <Shield size={14} /> Admin
            </Link>
          )}
        </nav>
        <div className="ml-auto flex items-center gap-1">
          <ThemeToggle />
          {user ? (
            <>
              <Link href="/settings" title="Account settings" className="rounded-md p-1.5 text-muted hover:bg-panel-2 hover:text-text">
                <Settings size={16} />
              </Link>
              <span className="hidden px-2 text-sm text-muted sm:inline">{user.display_name || user.email}</span>
              <button
                title="Sign out"
                onClick={async () => {
                  await signOut();
                  router.push("/");
                }}
                className="rounded-md p-1.5 text-muted hover:bg-panel-2 hover:text-text"
              >
                <LogOut size={16} />
              </button>
            </>
          ) : (
            <>
              <Link href="/login" className="rounded-md px-3 py-1.5 text-sm text-muted hover:text-text">
                Sign in
              </Link>
              <Link href="/register" className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-white hover:brightness-110">
                Create account
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  );
}
