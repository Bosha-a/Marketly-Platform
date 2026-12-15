// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LibraryFilters, localDayRangeToUtc, SEARCH_DEBOUNCE_MS } from "./LibraryFilters";

describe("LibraryFilters", () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("writes platform, kit, favorite, date range and search into filters, and blocks 1-char search", () => {
    const onChange = vi.fn();
    render(
      <LibraryFilters
        filters={{}}
        kits={[{ id: "kit-1", name: "Roastery" }]}
        onChange={onChange}
      />,
    );

    fireEvent.change(screen.getByLabelText(/platform/i), {
      target: { value: "instagram" },
    });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ platform: "instagram" }),
    );

    fireEvent.change(screen.getByLabelText(/brand kit/i), {
      target: { value: "kit-1" },
    });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ brand_kit_id: "kit-1" }),
    );

    fireEvent.click(screen.getByLabelText(/favorites only/i));
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ favorite: true }),
    );

    vi.useFakeTimers();
    const searchInput = screen.getByLabelText(/search captions/i);
    fireEvent.change(searchInput, { target: { value: "a" } });
    act(() => {
      vi.advanceTimersByTime(SEARCH_DEBOUNCE_MS);
    });
    expect(screen.getByText(/at least 2 characters/i)).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalledWith(expect.objectContaining({ q: "a" }));

    // Typing quickly sends one search, for the final text, after the pause.
    const callsBefore = onChange.mock.calls.length;
    fireEvent.change(searchInput, { target: { value: "cof" } });
    fireEvent.change(searchInput, { target: { value: "coffee" } });
    expect(onChange.mock.calls.length).toBe(callsBefore);
    act(() => {
      vi.advanceTimersByTime(SEARCH_DEBOUNCE_MS);
    });
    expect(onChange.mock.calls.length).toBe(callsBefore + 1);
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: "coffee" }),
    );
    vi.useRealTimers();

    fireEvent.change(screen.getByLabelText(/from date/i), {
      target: { value: "2026-12-10" },
    });
    const expectedFrom = new Date(2026, 11, 10, 0, 0, 0, 0).toISOString();
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ created_from: expectedFrom }),
    );

    const range = localDayRangeToUtc("2026-12-10", "2026-12-12");
    expect(range.created_from).toBe(new Date(2026, 11, 10, 0, 0, 0, 0).toISOString());
    expect(range.created_to).toBe(new Date(2026, 11, 13, 0, 0, 0, 0).toISOString());
  });

  it("keeps a reversed date range out of the filters and explains why", () => {
    const onChange = vi.fn();
    render(<LibraryFilters filters={{}} kits={[]} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText(/from date/i), { target: { value: "2026-12-12" } });
    onChange.mockClear();
    fireEvent.change(screen.getByLabelText(/to date/i), { target: { value: "2026-12-10" } });

    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText(/end date must be on or after/i)).toBeInTheDocument();
  });
});
