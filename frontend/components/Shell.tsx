import Link from "next/link";

export function Shell({
  children,
  width = "wide",
}: {
  children: React.ReactNode;
  width?: "wide" | "narrow";
}) {
  const max = width === "narrow" ? "max-w-lg" : "max-w-3xl";
  return <div className={`mx-auto w-full ${max} px-4 pb-28 pt-6`}>{children}</div>;
}

export function Brand() {
  return (
    <Link href="/" className="font-serif text-[2.6rem] leading-none tracking-tight text-ink">
      Pantry
    </Link>
  );
}
