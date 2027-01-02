import type { Metadata } from "next";
import { Suspense } from "react";
import { LibraryScreen } from "@/features/library/LibraryScreen";

export const metadata: Metadata = { title: "Library" };

export default function LibraryPage() {
  return (
    <Suspense fallback={<p role="status">Loading library…</p>}>
      <LibraryScreen />
    </Suspense>
  );
}
