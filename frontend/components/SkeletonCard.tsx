export function SkeletonCard({ count = 3 }: { count?: number }) {
  return (
    <ul className="mt-6 space-y-3" aria-hidden="true">
      {Array.from({ length: count }, (_, index) => (
        <li key={index} className="kitchen-card rounded-3xl p-4">
          <div className="skeleton h-5 w-2/3 rounded-full" />
          <div className="skeleton mt-3 h-3 w-1/2 rounded-full" />
          <div className="skeleton mt-4 h-10 w-full rounded-2xl" />
        </li>
      ))}
    </ul>
  );
}
