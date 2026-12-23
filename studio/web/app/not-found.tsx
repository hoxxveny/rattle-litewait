import Link from "next/link";

export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-3">
      <h1 className="text-2xl font-semibold">Not found</h1>
      <Link href="/" className="text-accent underline">Back to Rattle Studio</Link>
    </div>
  );
}
