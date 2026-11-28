"use client";

export function FilterPills({
  selected,
  categories,
  onSelect,
}: {
  selected: string | null;
  categories: string[];
  onSelect: (tag: string | null) => void;
}) {
  const filters = ["All", ...categories];
  return (
    <div className="mt-4 -mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
      {filters.map((filter) => {
        const active = filter === "All" ? selected === null : selected === filter;
        return (
          <button
            key={filter}
            type="button"
            aria-pressed={active}
            onClick={() => onSelect(filter === "All" ? null : filter)}
            className={`h-10 shrink-0 rounded-full px-4 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-herb ${
              active ? "bg-herb text-white" : "bg-card text-ink ring-1 ring-black/10"
            }`}
          >
            {filter}
          </button>
        );
      })}
    </div>
  );
}
