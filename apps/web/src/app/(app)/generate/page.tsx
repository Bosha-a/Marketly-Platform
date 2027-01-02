import type { Metadata } from "next";
import { GenerateScreen } from "@/features/generate/GenerateScreen";

export const metadata: Metadata = { title: "Generate" };

export default function GeneratePage() {
  return <GenerateScreen />;
}
