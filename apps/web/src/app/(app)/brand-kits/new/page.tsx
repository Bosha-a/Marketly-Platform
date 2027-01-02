import type { Metadata } from "next";
import { NewBrandKitScreen } from "@/features/brand-kits/BrandKitEditor";

export const metadata: Metadata = { title: "New Brand Kit" };

export default function NewBrandKitPage() {
  return <NewBrandKitScreen />;
}
