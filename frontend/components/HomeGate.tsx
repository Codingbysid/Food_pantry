"use client";

import { useSearchParams } from "next/navigation";
import { Library } from "./Library";
import { TonightScreen } from "./TonightScreen";

export function HomeGate() {
  const params = useSearchParams();
  return params.get("view") === "library" ? <Library /> : <TonightScreen />;
}
