"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

function isHttpUrl(value: string) {
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

export function AddRecipeBar() {
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");

  function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = url.trim();
    if (!isHttpUrl(next)) {
      setError("Paste a full Reel link, including https://");
      return;
    }
    router.push(`/add?url=${encodeURIComponent(next)}`);
  }

  return (
    <form onSubmit={onSubmit} className="rounded-3xl bg-card p-3 ring-1 ring-black/5">
      <label htmlFor="reel-url" className="block px-2 text-sm font-semibold text-muted">
        Add recipe
      </label>
      <div className="mt-2 flex gap-2">
        <input
          id="reel-url"
          value={url}
          onChange={(event) => {
            setUrl(event.target.value);
            if (error) setError("");
          }}
          inputMode="url"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          placeholder="Paste an Instagram Reel link"
          className="h-12 min-w-0 flex-1 rounded-2xl bg-[#f6f1e8] px-3 text-base text-ink outline-none ring-1 ring-transparent placeholder:text-[#8a8176] focus:ring-herb"
        />
        <button
          type="submit"
          className="h-12 shrink-0 rounded-2xl bg-herb px-4 text-base font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-herb"
        >
          Add
        </button>
      </div>
      {error ? (
        <p role="alert" className="px-2 pt-2 text-sm text-[#9a3412]">
          {error}
        </p>
      ) : null}
    </form>
  );
}
