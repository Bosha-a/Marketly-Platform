"use client";

export default function AppError({ error, reset }: { error: { digest?: string }; reset: () => void }) {
  return (
    <div role="alert" className="grid justify-items-start gap-4">
      <h1>This page didn&apos;t load</h1>
      <p>Try again. If it keeps happening, refresh the page.</p>
      {error.digest && <p className="text-sm">Reference: {error.digest}</p>}
      <button type="button" onClick={reset}>
        Try again
      </button>
    </div>
  );
}
