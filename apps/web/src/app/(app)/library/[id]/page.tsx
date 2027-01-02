import type { Metadata } from "next";
import { ItemScreen } from "@/features/library/ItemScreen";

export const metadata: Metadata = { title: "Post" };

export default async function ItemPage({ params }: { params: Promise<{ id: string }> }) {
  return <ItemScreen contentId={(await params).id} />;
}
