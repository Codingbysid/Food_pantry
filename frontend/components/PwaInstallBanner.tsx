"use client";

import { useEffect, useState } from "react";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
}

const DISMISS_STORAGE_KEY = "pantry_pwa_install_dismissed_v1";

function isStandaloneMode() {
  const navigatorWithStandalone = window.navigator as Navigator & { standalone?: boolean };
  return window.matchMedia("(display-mode: standalone)").matches || Boolean(navigatorWithStandalone.standalone);
}

function isIosSafari() {
  const ua = window.navigator.userAgent;
  const isIosDevice = /iPhone|iPad|iPod/i.test(ua);
  const isWebkit = /WebKit/i.test(ua);
  const isOtherBrowser = /CriOS|FxiOS|EdgiOS/i.test(ua);
  return isIosDevice && isWebkit && !isOtherBrowser;
}

function isMobileViewport() {
  return window.matchMedia("(max-width: 768px)").matches;
}

export function PwaInstallBanner() {
  const [visible, setVisible] = useState(false);
  const [iosGuideOpen, setIosGuideOpen] = useState(false);
  const [deferredPrompt, setDeferredPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [installing, setInstalling] = useState(false);

  useEffect(() => {
    if (isStandaloneMode()) return;
    if (window.localStorage.getItem(DISMISS_STORAGE_KEY) === "1") return;

    const handleBeforeInstallPrompt = (event: Event) => {
      event.preventDefault();
      setDeferredPrompt(event as BeforeInstallPromptEvent);
      setVisible(true);
    };
    const handleAppInstalled = () => {
      setVisible(false);
      setDeferredPrompt(null);
      window.localStorage.setItem(DISMISS_STORAGE_KEY, "1");
    };

    window.addEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
    window.addEventListener("appinstalled", handleAppInstalled);
    const showIos = window.setTimeout(() => {
      if (isIosSafari() && isMobileViewport()) setVisible(true);
    }, 0);

    return () => {
      window.clearTimeout(showIos);
      window.removeEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
      window.removeEventListener("appinstalled", handleAppInstalled);
    };
  }, []);

  function dismiss() {
    setVisible(false);
    setIosGuideOpen(false);
    window.localStorage.setItem(DISMISS_STORAGE_KEY, "1");
  }

  async function install() {
    if (deferredPrompt) {
      setInstalling(true);
      try {
        await deferredPrompt.prompt();
        const choice = await deferredPrompt.userChoice;
        if (choice.outcome === "accepted") setVisible(false);
      } finally {
        setInstalling(false);
        setDeferredPrompt(null);
      }
      return;
    }
    if (isIosSafari()) setIosGuideOpen((open) => !open);
  }

  if (!visible) return null;

  const iosDevice = isIosSafari();

  return (
    <div
      role="region"
      aria-label="Install Pantry"
      className="fixed inset-x-0 z-40 mx-auto max-w-3xl px-3 bottom-[calc(4rem+env(safe-area-inset-bottom))]"
    >
      <div className="rounded-3xl bg-card p-4 shadow-lg ring-1 ring-black/10">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <p className="font-semibold">Add Pantry to your home screen</p>
            <p className="mt-1 text-sm text-muted">
              {deferredPrompt
                ? "Install it for a full-screen kitchen view."
                : iosDevice
                  ? "Safari can add it from the Share menu."
                  : "Use the browser menu, then Add to Home screen."}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {deferredPrompt || iosDevice ? (
              <button
                type="button"
                onClick={install}
                disabled={installing}
                className="h-9 rounded-2xl bg-herb px-3 text-sm font-semibold text-white disabled:opacity-50"
              >
                {installing ? "Opening…" : deferredPrompt ? "Install" : iosGuideOpen ? "Hide steps" : "How to install"}
              </button>
            ) : null}
            <button type="button" onClick={dismiss} aria-label="Dismiss install banner" className="h-9 rounded-2xl px-2 text-sm text-muted">
              Close
            </button>
          </div>
        </div>
        {iosDevice && iosGuideOpen ? (
          <ol className="mt-3 space-y-1.5 rounded-2xl bg-paper p-3 text-sm">
            <li>
              <span className="font-semibold">1.</span> Tap Share in Safari, the square with an arrow.
            </li>
            <li>
              <span className="font-semibold">2.</span> Scroll and tap Add to Home Screen.
            </li>
            <li>
              <span className="font-semibold">3.</span> Tap Add.
            </li>
          </ol>
        ) : null}
      </div>
    </div>
  );
}
