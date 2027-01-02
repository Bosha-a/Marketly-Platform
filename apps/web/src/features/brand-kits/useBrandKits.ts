"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { putBrandKitLogo, type components } from "@marketly/api-client";
import { api } from "@/lib/api";
import { ApiRequestError, unwrap } from "@/lib/errors";
import { queryKeys } from "@/lib/query";
import type { BrandKitValues } from "./schema";

export type BrandKit = components["schemas"]["BrandKitOut"];
export type LogoKind = components["schemas"]["LogoKind"];

const PAGE_LIMIT = 50;
/** Signed logo links last 10 minutes, so a page left open gets new ones earlier. */
const LOGO_LINK_REFRESH_MS = 8 * 60 * 1000;

async function fetchAllBrandKits(): Promise<BrandKit[]> {
  const kits: BrandKit[] = [];
  let cursor: string | null = null;
  do {
    const page: components["schemas"]["Page_BrandKitOut_"] = unwrap(
      await api.GET("/api/v1/brand-kits", {
        params: { query: cursor ? { limit: PAGE_LIMIT, cursor } : { limit: PAGE_LIMIT } },
      }),
    );
    kits.push(...page.items);
    cursor = page.next_cursor ?? null;
  } while (cursor);
  return kits;
}

export function useBrandKits() {
  return useQuery({
    queryKey: queryKeys.brandKits,
    queryFn: fetchAllBrandKits,
    refetchInterval: LOGO_LINK_REFRESH_MS,
  });
}

function isAlreadyGone(error: unknown, code: string): boolean {
  return error instanceof ApiRequestError && error.code === code;
}

export function useBrandKitActions() {
  const queryClient = useQueryClient();
  const reload = () => queryClient.invalidateQueries({ queryKey: queryKeys.brandKits });

  const toBody = (values: BrandKitValues) => ({
    ...values,
    colors: values.colors.map((color) => ({ ...color, label: color.label || null })),
  });

  return {
    create: async (values: BrandKitValues) => {
      const kit = unwrap(await api.POST("/api/v1/brand-kits", { body: toBody(values) }));
      await reload();
      return kit;
    },
    update: async (id: string, values: BrandKitValues) => {
      const kit = unwrap(
        await api.PATCH("/api/v1/brand-kits/{brand_kit_id}", {
          params: { path: { brand_kit_id: id } },
          body: toBody(values),
        }),
      );
      await reload();
      return kit;
    },
    remove: async (id: string) => {
      const result = await api.DELETE("/api/v1/brand-kits/{brand_kit_id}", {
        params: { path: { brand_kit_id: id } },
      });
      if (result.error) {
        try {
          unwrap(result);
        } catch (error) {
          if (!isAlreadyGone(error, "brand_kit.not_found")) throw error;
        }
      }
      await reload();
    },
    saveLogo: async (id: string, kind: LogoKind, file: File) => {
      unwrap(await putBrandKitLogo(api, id, kind, file));
      await reload();
    },
    removeLogo: async (id: string, kind: LogoKind) => {
      const result = await api.DELETE("/api/v1/brand-kits/{brand_kit_id}/logos/{logo_kind}", {
        params: { path: { brand_kit_id: id, logo_kind: kind } },
      });
      if (result.error) {
        try {
          unwrap(result);
        } catch (error) {
          if (!isAlreadyGone(error, "asset.not_found")) throw error;
        }
      }
      await reload();
    },
  };
}
