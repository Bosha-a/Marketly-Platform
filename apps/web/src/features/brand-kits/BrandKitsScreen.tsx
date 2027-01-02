"use client";

import Link from "next/link";
import React, { useState } from "react";
import { ErrorNotice } from "@/components/ErrorNotice";
import { DeleteKitDialog } from "./DeleteKitDialog";
import { fontStack } from "./FontPreview";
import { MAX_KITS } from "./schema";
import { useBrandKitActions, useBrandKits, type BrandKit } from "./useBrandKits";

export function BrandKitsScreen() {
  const kits = useBrandKits();
  const { remove } = useBrandKitActions();
  const [pendingDelete, setPendingDelete] = useState<BrandKit | null>(null);
  const atLimit = (kits.data?.length ?? 0) >= MAX_KITS;

  return (
    <>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h1>Brand Kits</h1>
        {kits.data && kits.data.length > 0 && !atLimit && (
          <Link href="/brand-kits/new" className="btn-main">
            Create Brand Kit
          </Link>
        )}
      </div>
      {atLimit && (
        <p className="mb-6">You have {MAX_KITS} Brand Kits, the most you can keep.</p>
      )}

      {!kits.data && kits.isError && (
        <ErrorNotice error={kits.error} onRetry={() => void kits.refetch()} />
      )}
      {!kits.data && !kits.isError && (
        <div role="status" aria-label="Loading Brand Kits" className="grid gap-6">
          <div className="h-28 animate-pulse rounded-lg bg-stage" />
          <div className="h-28 animate-pulse rounded-lg bg-stage" />
        </div>
      )}
      {kits.data?.length === 0 && (
        <section aria-label="No Brand Kits" className="grid justify-items-start gap-4">
          <p>A Brand Kit holds your colors, fonts and logos, so every post looks like yours.</p>
          <Link href="/brand-kits/new" className="btn-main">
            Create your first Brand Kit
          </Link>
        </section>
      )}

      {kits.data && kits.data.length > 0 && (
        <ul>
          {kits.data.map((kit) => (
            <li
              key={kit.id}
              className="grid items-center gap-4 border-t border-line py-6 shell:grid-cols-[minmax(0,1.3fr)_minmax(0,1.4fr)_13rem_auto] shell:gap-6"
            >
              <div>
                <h2 dir="auto">{kit.name}</h2>
                <p style={{ fontFamily: fontStack(kit.fonts.heading) }}>
                  {kit.fonts.heading.family} for headings
                </p>
                <p className="text-sm text-ink-soft">{kit.fonts.body.family} for body text</p>
              </div>
              <ul
                aria-label="Colors"
                className="grid grid-cols-5 overflow-hidden rounded border border-line bg-surface sm:flex"
              >
                {kit.colors.map((color, index) => (
                  <li key={index} className="min-w-0 flex-1 text-center">
                    <span
                      aria-hidden="true"
                      className="block h-16"
                      style={{ backgroundColor: color.hex }}
                    />
                    <span className="block py-1 text-[0.8125rem] leading-[1.125rem]">
                      {color.hex}
                    </span>
                  </li>
                ))}
              </ul>
              {kit.logos.length > 0 ? (
                <KitLogo kit={kit} />
              ) : (
                <p className="grid h-24 place-items-center rounded border border-dashed border-control">
                  <Link href={`/brand-kits/${kit.id}`} aria-label={`Add a logo to ${kit.name}`}>
                    Add a logo
                  </Link>
                </p>
              )}
              <div className="flex gap-1 shell:flex-col">
                <Link
                  href={`/brand-kits/${kit.id}`}
                  className="btn"
                  aria-label={`Edit ${kit.name}`}
                >
                  Edit
                </Link>
                <button
                  type="button"
                  className="btn-quiet btn-danger"
                  aria-label={`Delete ${kit.name}`}
                  onClick={() => setPendingDelete(kit)}
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      {pendingDelete && (
        <DeleteKitDialog
          name={pendingDelete.name}
          onConfirm={() => remove(pendingDelete.id)}
          onClose={() => setPendingDelete(null)}
        />
      )}
    </>
  );
}

function KitLogo({ kit }: { kit: BrandKit }) {
  const onLight = kit.logos.find((logo) => logo.kind === "primary") ?? kit.logos[0]!;
  const onDark = kit.logos.find((logo) => logo.kind === "light") ?? onLight;
  return (
    <div className="grid h-24 grid-cols-2 overflow-hidden rounded border border-line">
      {[onLight, onDark].map((logo, index) => (
        <div
          key={index}
          className={`grid min-w-0 place-items-center p-2 ${index === 0 ? "bg-white" : "bg-[#222222]"}`}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={logo.url}
            alt={index === 0 ? `${kit.name} logo` : ""}
            className="max-h-20 max-w-full object-contain"
          />
        </div>
      ))}
    </div>
  );
}
