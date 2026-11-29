import type { Metadata, Viewport } from "next";
import { Suspense } from "react";
import { Newsreader, Source_Sans_3 } from "next/font/google";
import { AuthGate } from "@/components/AuthGate";
import { BottomNav } from "@/components/BottomNav";
import { EditorDomGuard } from "@/components/EditorDomGuard";
import { PwaInstallBanner } from "@/components/PwaInstallBanner";
import { PwaRegister } from "@/components/PwaRegister";
import { ToastProvider } from "@/components/ToastProvider";
import "./globals.css";

const sans = Source_Sans_3({
  subsets: ["latin"],
  variable: "--font-source",
  display: "swap",
});

const serif = Newsreader({
  subsets: ["latin"],
  variable: "--font-newsreader",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Pantry",
  description: "Save Instagram recipes, fill the gaps, and cook what you have.",
  applicationName: "Pantry",
  manifest: "/manifest.json",
  appleWebApp: {
    capable: true,
    title: "Pantry",
    statusBarStyle: "default",
  },
  icons: {
    icon: [
      { url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { url: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
    apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
  formatDetection: { telephone: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#FAF9F6",
  viewportFit: "cover",
};

export const instant = false;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${serif.variable} h-full antialiased`} suppressHydrationWarning>
      <head>
        <script
          id="strip-editor-dom-attrs"
          dangerouslySetInnerHTML={{
            __html: `(function () {
  var host = location.hostname;
  if (host !== "localhost" && host !== "127.0.0.1") return;
  var attr = "data-cursor-ref";
  function strip(node) {
    if (!node || node.nodeType !== 1) return;
    if (node.hasAttribute(attr)) node.removeAttribute(attr);
    var found = node.querySelectorAll("[" + attr + "]");
    for (var i = 0; i < found.length; i++) found[i].removeAttribute(attr);
  }
  var observer = new MutationObserver(function (records) {
    for (var i = 0; i < records.length; i++) {
      var record = records[i];
      if (record.type === "attributes" && record.target && record.target.removeAttribute) {
        record.target.removeAttribute(attr);
      }
      var added = record.addedNodes;
      for (var j = 0; j < added.length; j++) strip(added[j]);
    }
  });
  observer.observe(document.documentElement, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: [attr],
  });
  window.__pantryStopEditorDomGuard = function () {
    strip(document.documentElement);
    observer.disconnect();
    delete window.__pantryStopEditorDomGuard;
  };
})();`,
          }}
        />
      </head>
      <body className="min-h-dvh bg-[#FAF9F6] text-[#1C1917]" suppressHydrationWarning>
        <EditorDomGuard />
        <ToastProvider>
          <AuthGate>
            {children}
            <Suspense fallback={null}>
              <PwaInstallBanner />
              <BottomNav />
            </Suspense>
          </AuthGate>
        </ToastProvider>
        <PwaRegister />
      </body>
    </html>
  );
}
