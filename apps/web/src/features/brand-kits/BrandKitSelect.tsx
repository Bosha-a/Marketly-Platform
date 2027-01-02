import React from "react";
import type { BrandKit } from "./useBrandKits";

export interface BrandKitSelectProps {
  id: string;
  kits: Pick<BrandKit, "id" | "name">[];
  /** Empty until the user chooses. A kit is never chosen for them (FR-007). */
  value: string;
  onChange: (kitId: string) => void;
  error?: string;
}

export function BrandKitSelect({ id, kits, value, onChange, error }: BrandKitSelectProps) {
  return (
    <div className="grid gap-1">
      <label htmlFor={id}>Brand Kit</label>
      <select
        id={id}
        required
        value={value}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">Choose a Brand Kit</option>
        {kits.map((kit) => (
          <option key={kit.id} value={kit.id}>
            {kit.name}
          </option>
        ))}
      </select>
      {error && (
        <p id={`${id}-error`} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
