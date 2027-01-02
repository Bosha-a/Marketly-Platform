import React from "react";
import { messageFor } from "@/lib/errors";

export function ErrorNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { message, requestId } = messageFor(error);
  return (
    <div role="alert" className="grid justify-items-start gap-3 rounded-lg bg-error-bg p-4">
      <p className="font-semibold">{message}</p>
      {requestId && <p className="select-all text-sm">Reference: {requestId}</p>}
      {onRetry && (
        <button type="button" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}
