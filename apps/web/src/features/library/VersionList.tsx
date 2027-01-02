"use client";

import React from "react";
import type { components } from "@marketly/api-client";

import { formatLocalDate } from "./display";

type ContentVersion = components["schemas"]["ContentVersion"];

export interface VersionListProps {
  versions: ContentVersion[];
  currentId: string;
  onSelectVersion?: (contentId: string) => void;
}

export function VersionList({
  versions,
  currentId,
  onSelectVersion,
}: VersionListProps) {
  if (versions.length <= 1) {
    return null;
  }

  return (
    <nav aria-label="Version history">
      <h2>Versions</h2>
      <ol className="mt-2 grid gap-2">
        {versions.map((version, index) => {
          const label = `Version ${index + 1}`;
          const isCurrent = version.id === currentId;
          const sourceIndex = version.source_content_id
            ? versions.findIndex((item) => item.id === version.source_content_id)
            : -1;

          return (
            <li key={version.id}>
              {isCurrent ? (
                <span aria-current="true">{label}</span>
              ) : (
                <a
                  href={`/library/${version.id}`}
                  onClick={(e) => {
                    if (onSelectVersion) {
                      e.preventDefault();
                      onSelectVersion(version.id);
                    }
                  }}
                >
                  {label}
                </a>
              )}{" "}
              <time dateTime={version.created_at} className="text-sm text-ink-soft">
                {formatLocalDate(version.created_at)}
              </time>
              {sourceIndex >= 0 && <span> (from Version {sourceIndex + 1})</span>}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
