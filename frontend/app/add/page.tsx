import { Suspense } from "react";
import { AddRecipeFlow } from "@/components/AddRecipeFlow";

export default function AddPage() {
  return (
    <Suspense fallback={<p className="px-4 pt-8 text-muted">Opening the recipe card…</p>}>
      <AddRecipeFlow />
    </Suspense>
  );
}
