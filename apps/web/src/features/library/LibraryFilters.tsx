"use client";

import React, { useEffect, useRef, useState } from "react";
// Constants come from ./display, not ./useLibrary, so this component doesn't pull in the API
// client (and its environment checks) just to render.
import { SEARCH_MAX_LENGTH, SEARCH_MIN_LENGTH } from "./display";
import type { LibraryFiltersState, Platform } from "./useLibrary";

/** Wait this long after the last keystroke before searching, so typing isn't one request per key. */
export const SEARCH_DEBOUNCE_MS = 300;

export interface KitFilterOption {
  id: string;
  name: string;
}

export interface LibraryFiltersProps {
  filters: LibraryFiltersState;
  kits: KitFilterOption[];
  onChange: (next: LibraryFiltersState) => void;
}

function parseLocalDayStart(day: string): Date | null {
  const parts = day.split("-").map(Number);
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) {
    return null;
  }
  const [year, month, date] = parts as [number, number, number];
  return new Date(year, month - 1, date, 0, 0, 0, 0);
}

/**
 * Convert local `YYYY-MM-DD` calendar dates into a half-open UTC range
 * `[start of fromDay, start of day after toDay)`.
 */
export function localDayRangeToUtc(
  fromDay?: string,
  toDay?: string,
): { created_from?: string; created_to?: string } {
  const out: { created_from?: string; created_to?: string } = {};
  if (fromDay) {
    const start = parseLocalDayStart(fromDay);
    if (start) {
      out.created_from = start.toISOString();
    }
  }
  if (toDay) {
    const endStart = parseLocalDayStart(toDay);
    if (endStart) {
      endStart.setDate(endStart.getDate() + 1);
      out.created_to = endStart.toISOString();
    }
  }
  return out;
}

function utcIsoToLocalDay(iso?: string): string {
  if (!iso) {
    return "";
  }
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) {
    return "";
  }
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

/** The last included local day of an exclusive `created_to`. */
function exclusiveEndToLocalDay(iso?: string): string {
  if (!iso) {
    return "";
  }
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) {
    return "";
  }
  dt.setDate(dt.getDate() - 1);
  return utcIsoToLocalDay(dt.toISOString());
}

export function LibraryFilters({ filters, kits, onChange }: LibraryFiltersProps) {
  const [searchDraft, setSearchDraft] = useState(filters.q ?? "");
  const [fromDay, setFromDay] = useState(() => utcIsoToLocalDay(filters.created_from));
  const [toDay, setToDay] = useState(() => exclusiveEndToLocalDay(filters.created_to));

  const searchTooShort =
    searchDraft.trim().length > 0 && searchDraft.trim().length < SEARCH_MIN_LENGTH;
  const dateRangeInvalid = Boolean(fromDay && toDay && fromDay > toDay);

  // The debounce timer must see the latest filters and callback, not the ones from the render
  // that started it.
  const latest = useRef({ filters, onChange });
  latest.current = { filters, onChange };

  // A filter cleared from outside (for example "Clear filters") empties the box too.
  useEffect(() => {
    if (filters.q === undefined) {
      setSearchDraft((draft) =>
        draft.trim().length >= SEARCH_MIN_LENGTH ? "" : draft,
      );
    }
  }, [filters.q]);

  // The date inputs follow the applied range too. A reversed range is never applied, so it stays
  // as typed until the applied one changes.
  useEffect(() => {
    setFromDay(utcIsoToLocalDay(filters.created_from));
    setToDay(exclusiveEndToLocalDay(filters.created_to));
  }, [filters.created_from, filters.created_to]);

  // A saved link can filter by a deleted kit, or by one that hasn't loaded yet.
  const kitMissing =
    filters.brand_kit_id !== undefined && !kits.some((kit) => kit.id === filters.brand_kit_id);

  useEffect(() => {
    const trimmed = searchDraft.trim();
    const nextQ = trimmed.length >= SEARCH_MIN_LENGTH ? trimmed : undefined;
    if (trimmed.length > 0 && nextQ === undefined) {
      return;
    }
    if (nextQ === latest.current.filters.q) {
      return;
    }
    const timer = setTimeout(() => {
      const next: LibraryFiltersState = { ...latest.current.filters };
      if (nextQ) {
        next.q = nextQ;
      } else {
        delete next.q;
      }
      latest.current.onChange(next);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchDraft]);

  function updateDates(nextFrom: string, nextTo: string) {
    setFromDay(nextFrom);
    setToDay(nextTo);
    if (nextFrom && nextTo && nextFrom > nextTo) {
      // Keep the inputs as typed, show the hint, and leave the applied range alone; the API
      // would refuse an empty range.
      return;
    }
    const utc = localDayRangeToUtc(nextFrom || undefined, nextTo || undefined);
    const next: LibraryFiltersState = { ...filters };
    if (utc.created_from) {
      next.created_from = utc.created_from;
    } else {
      delete next.created_from;
    }
    if (utc.created_to) {
      next.created_to = utc.created_to;
    } else {
      delete next.created_to;
    }
    onChange(next);
  }

  return (
    <form
      aria-label="Filter library"
      className="mb-6 grid items-start gap-4 border-b border-line pb-6 sm:grid-cols-2 xl:grid-cols-[minmax(0,1.5fr)_repeat(4,minmax(0,1fr))]"
      onSubmit={(e) => {
        e.preventDefault();
      }}
    >
      <div className="grid gap-1">
        <label htmlFor="library-filter-search">Search captions</label>
        <input
          id="library-filter-search"
          type="search"
          dir="auto"
          maxLength={SEARCH_MAX_LENGTH}
          value={searchDraft}
          aria-describedby={searchTooShort ? "library-search-hint" : undefined}
          onChange={(e) => setSearchDraft(e.target.value)}
        />
        {searchTooShort && (
          <p id="library-search-hint" role="status">
            Enter at least 2 characters to search.
          </p>
        )}
      </div>

      <div className="grid gap-1">
        <label htmlFor="library-filter-platform">Platform</label>
        <select
          id="library-filter-platform"
          value={filters.platform ?? ""}
          onChange={(e) => {
            const val = e.target.value;
            const next: LibraryFiltersState = { ...filters };
            if (val) {
              next.platform = val as Platform;
            } else {
              delete next.platform;
            }
            onChange(next);
          }}
        >
          <option value="">All platforms</option>
          <option value="facebook">Facebook</option>
          <option value="instagram">Instagram</option>
          <option value="linkedin">LinkedIn</option>
        </select>
      </div>

      <div className="grid gap-1">
        <label htmlFor="library-filter-kit">Brand Kit</label>
        <select
          id="library-filter-kit"
          value={filters.brand_kit_id ?? ""}
          onChange={(e) => {
            const val = e.target.value;
            const next: LibraryFiltersState = { ...filters };
            if (val) {
              next.brand_kit_id = val;
            } else {
              delete next.brand_kit_id;
            }
            onChange(next);
          }}
        >
          <option value="">All Brand Kits</option>
          {kitMissing && (
            <option value={filters.brand_kit_id}>Selected Brand Kit (unavailable)</option>
          )}
          {kits.map((kit) => (
            <option key={kit.id} value={kit.id}>
              {kit.name}
            </option>
          ))}
        </select>
      </div>

      <div className="order-last">
        <label htmlFor="library-filter-favorite" className="flex items-center gap-3 font-normal">
          <input
            id="library-filter-favorite"
            type="checkbox"
            checked={filters.favorite === true}
            onChange={(e) => {
              const next: LibraryFiltersState = { ...filters };
              if (e.target.checked) {
                next.favorite = true;
              } else {
                delete next.favorite;
              }
              onChange(next);
            }}
          />
          Favorites only
        </label>
      </div>

      <div className="grid gap-1">
        <label htmlFor="library-filter-from">From date</label>
        <input
          id="library-filter-from"
          type="date"
          value={fromDay}
          onChange={(e) => updateDates(e.target.value, toDay)}
        />
      </div>

      <div className="grid gap-1">
        <label htmlFor="library-filter-to">To date</label>
        <input
          id="library-filter-to"
          type="date"
          value={toDay}
          onChange={(e) => updateDates(fromDay, e.target.value)}
          aria-invalid={dateRangeInvalid}
          aria-describedby={dateRangeInvalid ? "library-date-hint" : undefined}
        />
        {dateRangeInvalid && (
          <p id="library-date-hint" role="status">
            The end date must be on or after the start date.
          </p>
        )}
      </div>
    </form>
  );
}
