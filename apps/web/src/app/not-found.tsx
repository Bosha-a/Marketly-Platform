import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <main className="mx-auto grid max-w-md gap-4 px-4 py-16">
      <h1>Page not found</h1>
      <p>This page doesn&apos;t exist, or it has moved.</p>
      <p>
        <Link href="/generate">Go to Generate</Link>
      </p>
    </main>
  );
}
