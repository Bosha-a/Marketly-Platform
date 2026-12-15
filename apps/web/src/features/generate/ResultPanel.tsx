"use client";

import { useQuery } from "@tanstack/react-query";
import React, { useState } from "react";
import type { ApiError, components } from "@marketly/api-client";

import { api } from "@/lib/api";
import { formatForCopy } from "@/lib/content/formatForCopy";

type ContentItemOut = components["schemas"]["ContentItemOut"];
type GenerationOut = components["schemas"]["GenerationOut"];

export interface ContentApiClient {
  GET: (
    path: "/api/v1/content/{content_id}",
    init: { params: { path: { content_id: string } } },
  ) => Promise<{ data?: ContentItemOut; error?: ApiError }>;
}

export interface ResultPanelProps {
  generation: GenerationOut;
  client?: ContentApiClient;
}

export function ResultPanel({ generation, client }: ResultPanelProps) {
  const apiClient = client ?? (api as unknown as ContentApiClient);
  const contentId = generation.content_id;
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");

  const query = useQuery<ContentItemOut, Error>({
    queryKey: ["content", contentId],
    enabled: Boolean(contentId),
    queryFn: async () => {
      if (!contentId) {
        throw new Error("No content_id available.");
      }
      const res = await apiClient.GET("/api/v1/content/{content_id}", {
        params: { path: { content_id: contentId } },
      });
      if (res.error || !res.data) {
        throw new Error(res.error?.error.message ?? "Could not load generated content.");
      }
      return res.data;
    },
  });

  if (!contentId) {
    return null;
  }

  if (query.isLoading) {
    return <p role="status">Loading result…</p>;
  }

  if (query.error || !query.data) {
    return <p role="alert">{query.error?.message ?? "Could not load generated content."}</p>;
  }

  const content = query.data;
  const isPartial = generation.status === "partially_succeeded";

  async function handleCopy() {
    const text = formatForCopy(content.caption, content.hashtags, content.platform);
    try {
      await navigator.clipboard.writeText(text);
      setCopyState("copied");
    } catch {
      // Clipboard access can be denied (permissions, insecure context, unfocused document).
      setCopyState("failed");
    }
  }

  return (
    <section aria-label="Generated result">
      {content.image_url && (
        <div>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={content.image_url}
            alt={`Generated ${content.platform} post visual`}
            width={content.image_width ?? undefined}
            height={content.image_height ?? undefined}
          />
          {content.download_url && (
            <p>
              <a href={content.download_url} download>
                Download image
              </a>
            </p>
          )}
        </div>
      )}

      <p dir="auto">{content.caption}</p>

      {content.hashtags.length > 0 && (
        <ul dir="auto" aria-label="Hashtags">
          {content.hashtags.map((tag) => (
            <li key={tag}>{tag}</li>
          ))}
        </ul>
      )}

      <div>
        <button type="button" onClick={handleCopy}>
          {copyState === "copied" ? "Copied" : "Copy"}
        </button>
        {copyState === "failed" && (
          <span role="status">Couldn&apos;t copy. Select the caption and copy it manually.</span>
        )}

        <a href={`/library/${content.id}`}>Open in library</a>

        {isPartial && (
          <span>
            <button type="button" disabled aria-describedby="retry-image-hint">
              Retry image
            </button>
            <span id="retry-image-hint">Coming soon</span>
          </span>
        )}
      </div>
    </section>
  );
}
