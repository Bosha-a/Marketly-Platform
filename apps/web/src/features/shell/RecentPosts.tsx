"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import React from "react";
import { PLATFORM_LABELS } from "@/features/library/display";
import { contentKeys, type ContentPage, type LibraryApiClient } from "@/features/library/useLibrary";
import { api } from "@/lib/api";
import { unwrap } from "@/lib/errors";

export const RECENT_LIMIT = 8;

/** The newest saved posts, for getting back to recent work. */
export function RecentPosts({ client }: { client?: LibraryApiClient }) {
  const apiClient = client ?? (api as unknown as LibraryApiClient);
  const pathname = usePathname();
  // Stored under the list key in the list shape, so a delete in the library updates this too.
  const query = useInfiniteQuery<ContentPage, Error>({
    queryKey: [...contentKeys.lists(), "recent"],
    initialPageParam: undefined,
    queryFn: async () =>
      unwrap(
        await apiClient.GET("/api/v1/content", { params: { query: { limit: RECENT_LIMIT } } }),
      ),
    getNextPageParam: () => undefined,
  });
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <section aria-labelledby="recent-posts-title" className="min-h-0 overflow-y-auto">
      <h2 id="recent-posts-title" className="px-3 pb-1 text-sm leading-5 text-ink-soft">
        Recent posts
      </h2>
      {query.isLoading && (
        <p role="status" className="px-3 text-sm text-ink-soft">
          Loading…
        </p>
      )}
      {query.isError && !query.data && (
        <div className="px-3 text-sm">
          <p role="alert">Recent posts didn&apos;t load.</p>
          <button type="button" className="btn-quiet px-0" onClick={() => void query.refetch()}>
            Retry
          </button>
        </div>
      )}
      {query.data && items.length === 0 && (
        <p className="px-3 text-sm text-ink-soft">Posts you generate appear here.</p>
      )}
      {items.length > 0 && (
        <ul>
          {items.map((item) => (
            <li key={item.id}>
              <Link
                href={`/library/${item.id}`}
                className="nav-link text-sm font-normal"
                aria-current={pathname === `/library/${item.id}` ? "page" : undefined}
              >
                <span className="sr-only">{PLATFORM_LABELS[item.platform]} post:</span>{" "}
                <span dir="auto" className="block w-full truncate">
                  {item.caption_preview}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
