"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import React from "react";
import type { ApiError, components } from "@marketly/api-client";

import { CopyButton } from "@/components/CopyButton";
import { api } from "@/lib/api";
import { errorText, unwrap } from "@/lib/errors";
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
      return unwrap(res);
    },
  });

  if (!contentId) {
    return null;
  }

  if (query.isLoading) {
    return <p role="status">Loading result…</p>;
  }

  if (query.error || !query.data) {
    return <p role="alert">{errorText(query.error)}</p>;
  }

  const content = query.data;
  const isPartial = generation.status === "partially_succeeded";

  return (
    <section aria-label="Generated result" className="grid gap-4">
      {content.image_url && (
        <div>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            className="h-auto w-full rounded bg-stage"
            src={content.image_url}
            alt={`Generated ${content.platform} post visual`}
            width={content.image_width ?? undefined}
            height={content.image_height ?? undefined}
          />
          {content.download_url && (
            <p className="mt-2">
              <a href={content.download_url} download>
                Download image
              </a>
            </p>
          )}
        </div>
      )}

      <p dir="auto" className="whitespace-pre-line text-lg leading-7.5">
        {content.caption}
      </p>

      {content.hashtags.length > 0 && (
        <ul aria-label="Hashtags" className="flex flex-wrap gap-x-3 text-link">
          {content.hashtags.map((tag) => (
            <li key={tag} dir="auto">
              {tag}
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <CopyButton
          text={formatForCopy(content.caption, content.hashtags, content.platform)}
        />

        <Link href={`/library/${content.id}`} className="btn">
          Open in library
        </Link>

        {isPartial && (
          <Link href={`/library/${content.id}`} className="btn">
            Retry image
          </Link>
        )}
      </div>
    </section>
  );
}
