import { Suspense } from "react";
import { HomeGate } from "@/components/HomeGate";

export default function HomePage() {
  return (
    <Suspense fallback={<p className="px-4 pt-8 text-muted">Loading tonight’s recipes…</p>}>
      <HomeGate />
    </Suspense>
  );
}
