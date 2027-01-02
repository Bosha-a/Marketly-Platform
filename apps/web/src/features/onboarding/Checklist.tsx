"use client";

import Link from "next/link";
import React from "react";
import { ErrorNotice } from "@/components/ErrorNotice";
import { useOnboarding } from "./useOnboarding";

/** The three steps to a first post (FR-006). Renders nothing once they are all done. */
export function Checklist() {
  const onboarding = useOnboarding();

  if (onboarding.state === "error") {
    return (
      <div className="mb-8">
        <ErrorNotice error={onboarding.error} onRetry={onboarding.retry} />
      </div>
    );
  }
  if (onboarding.state !== "incomplete") {
    return null;
  }
  const { hasKey, hasBrandKit, hasContent } = onboarding.progress;
  const steps = [
    { label: "Add an API key", href: "/settings/api-keys", done: hasKey },
    { label: "Create a Brand Kit", href: "/brand-kits/new", done: hasBrandKit },
    { label: "Create your first post", href: "/generate", done: hasContent },
  ];

  return (
    <section aria-labelledby="checklist-title" className="mb-8 rounded-lg bg-tint p-4 sm:p-6">
      <h2 id="checklist-title" className="mb-3">
        Three steps to your first post
      </h2>
      <ol className="grid gap-3 shell:grid-cols-3">
        {steps.map((step, index) => (
          <li key={step.href} className="flex items-baseline gap-3">
            <span aria-hidden="true" className="font-bold">
              {index + 1}
            </span>
            {step.done ? (
              <span>
                {step.label}{" "}
                <span className="rounded-full bg-success-bg px-3 py-1 text-sm font-semibold text-success">
                  Done
                </span>
              </span>
            ) : (
              <Link href={step.href}>{step.label}</Link>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
