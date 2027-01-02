import type { Metadata } from "next";
import { BrandKitsScreen } from "@/features/brand-kits/BrandKitsScreen";

export const metadata: Metadata = { title: "Brand Kits" };

export default function BrandKitsPage() {
  return <BrandKitsScreen />;
}
