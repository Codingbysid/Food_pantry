"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { SettingsModal } from "./SettingsModal";

const ITEMS = [
  { href: "/", label: "Tonight", match: (path: string) => path === "/" || path.startsWith("/recipes") || path.startsWith("/add") },
  { href: "/pantry", label: "Pantry", match: (path: string) => path.startsWith("/pantry") },
  { href: "/chat", label: "Chat", match: (path: string) => path.startsWith("/chat") },
  { href: "/shopping", label: "Shopping", match: (path: string) => path.startsWith("/shopping") },
];

export function BottomNav() {
  const pathname = usePathname();
  const [settingsOpen, setSettingsOpen] = useState(false);

  return (
    <>
      <nav
        aria-label="Primary"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-paper/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md"
      >
        <ul className="mx-auto grid h-16 max-w-3xl grid-cols-5">
          {ITEMS.map((item) => {
            const current = item.match(pathname);
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  aria-current={current ? "page" : undefined}
                  className="flex h-16 items-center justify-center text-[11px] font-semibold active:scale-95"
                >
                  <span
                    className={`flex min-h-10 min-w-14 flex-col items-center justify-center gap-0.5 rounded-2xl px-2 ${
                      current ? "bg-stone-100 text-stone-900" : "text-muted"
                    }`}
                  >
                    <NavIcon name={item.label} />
                    {item.label}
                  </span>
                </Link>
              </li>
            );
          })}
          <li>
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              aria-pressed={settingsOpen}
              className="flex h-16 w-full items-center justify-center text-[11px] font-semibold active:scale-95"
            >
              <span
                className={`flex min-h-10 min-w-14 flex-col items-center justify-center gap-0.5 rounded-2xl px-2 ${
                  settingsOpen ? "bg-stone-100 text-stone-900" : "text-muted"
                }`}
              >
                <NavIcon name="Settings" />
                Settings
              </span>
            </button>
          </li>
        </ul>
      </nav>
      {settingsOpen ? <SettingsModal isOpen onClose={() => setSettingsOpen(false)} /> : null}
    </>
  );
}

function NavIcon({ name }: { name: string }) {
  const common = "h-5 w-5";
  if (name === "Tonight") {
    return (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className={common} aria-hidden="true">
        <circle cx="12" cy="12" r="4" />
        <path strokeLinecap="round" d="M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6l1.4 1.4m10 10 1.4 1.4m0-12.8-1.4 1.4m-10 10L5.6 18.4" />
      </svg>
    );
  }
  if (name === "Pantry") {
    return (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className={common} aria-hidden="true">
        <path strokeLinecap="round" d="M4 7h16M6 3h12v18H6zM9 11h6" />
      </svg>
    );
  }
  if (name === "Chat") {
    return (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className={common} aria-hidden="true">
        <path strokeLinecap="round" strokeLinejoin="round" d="M5 6h14v9H8l-3 3z" />
      </svg>
    );
  }
  if (name === "Shopping") {
    return (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className={common} aria-hidden="true">
        <path strokeLinecap="round" strokeLinejoin="round" d="M8 7h11l-1 9H8L6 4H3m5 15h.01M17 19h.01" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className={common} aria-hidden="true">
      <circle cx="12" cy="12" r="3" />
      <path strokeLinecap="round" d="M12 3.5v2M12 18.5v2M3.5 12h2M18.5 12h2M5.8 5.8l1.4 1.4M16.8 16.8l1.4 1.4M18.2 5.8l-1.4 1.4M7.2 16.8l-1.4 1.4" />
    </svg>
  );
}
