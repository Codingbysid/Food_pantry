"use client";

import { useParams, useSearchParams } from "next/navigation";
import { RecipeDetail } from "./RecipeDetail";

export function RecipeRoute() {
  const params = useParams<{ id: string }>();
  const search = useSearchParams();
  const id = Array.isArray(params.id) ? params.id[0] : params.id;
  return <RecipeDetail id={id} startAdapt={search.get("adapt") === "1"} initialRequest={search.get("request") || ""} />;
}
