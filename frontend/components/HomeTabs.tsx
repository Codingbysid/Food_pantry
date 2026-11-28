"use client";

import Link from "next/link";

export function HomeTabs({ view }: { view: "tonight" | "library" }) {
  const item = (href: string, label: string, current: boolean) => (
    <Link
      href={href}
      aria-current={current ? "page" : undefined}
      className={`flex h-10 items-center rounded-full px-4 text-sm font-semibold ${
        current ? "bg-herb text-white" : "bg-card text-ink ring-1 ring-black/10"
      }`}
    >
      {label}
    </Link>
  );

  return (
    <div className="mb-5 flex gap-2">
      {item("/", "Tonight's picks", view === "tonight")}
      {item("/?view=library", "All saved", view === "library")}
    </div>
  );
}
