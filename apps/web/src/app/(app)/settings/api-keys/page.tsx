import type { Metadata } from "next";
import { ApiKeysScreen } from "@/features/credentials/ApiKeysScreen";

export const metadata: Metadata = { title: "API keys" };

export default function ApiKeysPage() {
  return <ApiKeysScreen />;
}
