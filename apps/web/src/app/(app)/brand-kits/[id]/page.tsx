import type { Metadata } from "next";
import { BrandKitEditor } from "@/features/brand-kits/BrandKitEditor";

export const metadata: Metadata = { title: "Edit Brand Kit" };

export default async function BrandKitPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ created?: string }>;
}) {
  return (
    <BrandKitEditor
      kitId={(await params).id}
      justCreated={(await searchParams).created === "1"}
    />
  );
}
