export type User = {
  id: string;
  email: string;
  display_name: string;
  role: "user" | "admin";
  email_verified: boolean;
  created_at: string;
};

export type FileEntry = {
  path: string;
  kind: "file" | "dir";
  size: number;
  sha256: string;
  language: string;
};

export type ProjectSettings = {
  deps: string[];
  o3: boolean;
  const_eval: boolean;
  axioms: string[];
};

export type BuildMode = "verified" | "unproved" | "run";
export type BuildStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled" | "timed_out" | "error";

export type Artifact = {
  id: string;
  kind: "executable" | "axioms" | "log";
  name: string;
  size: number;
  sha256: string;
  proved: boolean;
  created_at: string;
};

export type Build = {
  id: string;
  project_id: string;
  mode: BuildMode;
  status: BuildStatus;
  verdict: "passed" | "failed" | "none";
  exit_code: number | null;
  error_message: string;
  toolchain_version: string;
  snapshot_id: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  worker_id: string | null;
  retry_of: string | null;
  run_of: string | null;
  cpu_seconds: number | null;
  cpu_seconds_estimated: boolean;
  wall_seconds: number | null;
  peak_memory_mb: number | null;
  log_bytes: number;
  log_truncated: boolean;
  limits: Record<string, number>;
  proved: boolean;
  artifacts?: Artifact[];
  events?: { kind: string; message: string; at: string }[];
};

export type Project = {
  id: string;
  name: string;
  crate_name: string;
  kind: "binary" | "library";
  settings: ProjectSettings;
  toolchain_version: string | null;
  template_id: string | null;
  created_at: string;
  updated_at: string;
  files?: FileEntry[];
  generated_files?: Record<string, string>;
  config_error?: string;
  last_build?: Build | null;
};

export type Template = {
  id: string;
  title: string;
  description: string;
  category: string;
  kind: "binary" | "library";
  status: "untested" | "works" | "fails";
  upstream_path: string;
  upstream_commit: string;
  checked_with?: string | null;
};

export type Toolchain = {
  version: string;
  upstream_commit: string;
  status: string;
  is_default: boolean;
  workers_online: number;
  bazel_version?: string | null;
};

export type ToolchainInfo = {
  toolchains: Toolchain[];
  default: string | null;
  upstream: { repository: string; commit: string };
  workers_online: number;
};
