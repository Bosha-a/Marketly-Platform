"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React from "react";
import { useSetup } from "@/features/generate/useSetup";
import { messageFor } from "@/lib/errors";
import { ItemView } from "./ItemView";

export function ItemScreen({ contentId }: { contentId: string }) {
  const router = useRouter();
  const setup = useSetup();
  return (
    <>
      <p className="mb-2">
        <Link href="/library">Back to library</Link>
      </p>
      <h1 className="mb-6">Post</h1>
      <ItemView
        contentId={contentId}
        brandKits={setup.brandKits}
        credentials={setup.credentials}
        models={setup.models}
        isLoadingSetup={setup.isLoading}
        setupError={setup.error ? messageFor(setup.error).message : null}
        onSelectVersion={(nextId) => router.push(`/library/${nextId}`)}
      />
    </>
  );
}
