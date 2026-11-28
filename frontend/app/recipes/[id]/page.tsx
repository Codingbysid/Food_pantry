import { Suspense } from "react";
import { RecipeRoute } from "@/components/RecipeRoute";

export default function RecipePage() {
  return (
    <Suspense fallback={<p className="px-4 pt-8 text-muted">Loading recipe…</p>}>
      <RecipeRoute />
    </Suspense>
  );
}
