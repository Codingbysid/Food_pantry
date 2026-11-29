"use client";

import { useEffect, useRef, useState } from "react";

const MAX_IMAGES = 8;

type Shot = { file: File; url: string };

const REASON_LABELS: Record<string, string> = {
  instagram_login_wall: "Instagram login wall",
  instagram_rate_limited: "Rate limited by Instagram",
  download_timeout: "Download timed out",
  video_unavailable: "Video unavailable",
  parse_failed: "Extraction needs more detail",
};

export function FallbackIngest({
  message,
  reason,
  requestId,
  busy,
  initialCaption = "",
  onCaptionChange,
  onSubmit,
  onManualCreate,
  onLoadSample,
}: {
  message: string;
  reason?: string | null;
  requestId?: string | null;
  busy: boolean;
  initialCaption?: string;
  onCaptionChange?: (caption: string) => void;
  onSubmit: (caption: string, images: File[]) => void;
  onManualCreate?: () => void;
  onLoadSample?: () => void;
}) {
  const [tab, setTab] = useState<"caption" | "screenshots">("caption");
  const [caption, setCaption] = useState(initialCaption);
  const [images, setImages] = useState<Shot[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [localError, setLocalError] = useState("");
  const imagesRef = useRef<Shot[]>([]);

  useEffect(() => {
    imagesRef.current = images;
  }, [images]);

  useEffect(() => {
    return () => {
      imagesRef.current.forEach((shot) => URL.revokeObjectURL(shot.url));
    };
  }, []);

  function updateCaption(next: string) {
    setCaption(next);
    onCaptionChange?.(next);
  }

  function addFiles(list: FileList | File[]) {
    const incoming = Array.from(list).filter((file) => file.type.startsWith("image/"));
    if (incoming.length === 0) {
      setLocalError("Choose image files, such as a screenshot of the recipe.");
      return;
    }
    setImages((current) => {
      const next = [
        ...current,
        ...incoming.map((file) => ({ file, url: URL.createObjectURL(file) })),
      ];
      next.slice(MAX_IMAGES).forEach((shot) => URL.revokeObjectURL(shot.url));
      return next.slice(0, MAX_IMAGES);
    });
    setLocalError("");
    setTab("screenshots");
  }

  function removeImage(index: number) {
    setImages((current) => {
      const removed = current[index];
      if (removed) URL.revokeObjectURL(removed.url);
      return current.filter((_, itemIndex) => itemIndex !== index);
    });
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!caption.trim() && images.length === 0) {
      setLocalError("Paste a caption or add a screenshot.");
      return;
    }
    onSubmit(
      caption.trim(),
      images.map((shot) => shot.file),
    );
  }

  const reasonBadge = reason ? REASON_LABELS[reason] : null;

  return (
    <form onSubmit={submit} aria-busy={busy} className="rounded-3xl bg-card p-4 ring-1 ring-black/5">
      {reasonBadge ? (
        <span className="inline-block rounded-full bg-banner px-3 py-1 text-xs font-semibold text-banner-ink">
          {reasonBadge}
        </span>
      ) : null}
      <p className="mt-2 font-serif text-3xl leading-tight">Finish importing this recipe</p>
      <p className="mt-2 text-muted">{message}</p>

      <div role="tablist" aria-label="How to finish this recipe" className="mt-4 grid grid-cols-2 gap-2">
        <button
          type="button"
          role="tab"
          id="tab-caption"
          aria-selected={tab === "caption"}
          aria-controls="panel-caption"
          onClick={() => setTab("caption")}
          className={`h-11 rounded-2xl text-sm font-semibold ${
            tab === "caption" ? "bg-herb text-white" : "bg-[#f6f1e8] text-ink"
          }`}
        >
          Paste caption
        </button>
        <button
          type="button"
          role="tab"
          id="tab-screenshots"
          aria-selected={tab === "screenshots"}
          aria-controls="panel-screenshots"
          onClick={() => setTab("screenshots")}
          className={`h-11 rounded-2xl text-sm font-semibold ${
            tab === "screenshots" ? "bg-herb text-white" : "bg-[#f6f1e8] text-ink"
          }`}
        >
          Screenshots{images.length > 0 ? ` (${images.length})` : ""}
        </button>
      </div>

      <div
        role="tabpanel"
        id="panel-caption"
        aria-labelledby="tab-caption"
        hidden={tab !== "caption"}
        className="mt-4"
      >
        <label htmlFor="caption" className="text-sm font-semibold text-muted">
          Caption
        </label>
        <textarea
          id="caption"
          value={caption}
          onChange={(event) => updateCaption(event.target.value)}
          rows={7}
          placeholder="Paste the Reel caption, including ingredients and steps if they’re written out."
          className="mt-2 w-full rounded-2xl bg-[#f6f1e8] px-3 py-3 text-base leading-relaxed outline-none ring-1 ring-transparent focus:ring-herb"
        />
      </div>

      <div
        role="tabpanel"
        id="panel-screenshots"
        aria-labelledby="tab-screenshots"
        hidden={tab !== "screenshots"}
        className="mt-4"
      >
        <label
          htmlFor="screenshots"
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragOver(false);
            addFiles(event.dataTransfer.files);
          }}
          className={`flex min-h-36 cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed px-4 py-6 text-center ${
            dragOver ? "border-herb bg-[#e7f3ef]" : "border-[#d9d0c3] bg-[#f6f1e8]"
          }`}
        >
          <span className="font-semibold">Drop screenshots here</span>
          <span className="mt-1 text-sm text-muted">or tap to choose up to {MAX_IMAGES} photos</span>
          <input
            id="screenshots"
            type="file"
            accept="image/*"
            multiple
            className="sr-only"
            onChange={(event) => {
              if (event.target.files) addFiles(event.target.files);
              event.target.value = "";
            }}
          />
        </label>
        {images.length > 0 ? (
          <ul className="mt-3 grid grid-cols-3 gap-2">
            {images.map((shot, index) => (
              <li key={shot.url} className="relative">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={shot.url} alt="" className="h-24 w-full rounded-xl object-cover" />
                <button
                  type="button"
                  onClick={() => removeImage(index)}
                  className="absolute right-1 top-1 rounded-full bg-ink/80 px-2 py-1 text-xs font-semibold text-white"
                  aria-label={`Remove screenshot ${index + 1}`}
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      {localError ? (
        <p role="alert" className="mt-3 text-sm text-[#9a3412]">
          {localError}
        </p>
      ) : null}

      <button
        type="submit"
        disabled={busy}
        className="mt-4 h-12 w-full rounded-2xl bg-herb text-base font-semibold text-white disabled:opacity-60"
      >
        {busy ? "Extracting ingredients & steps…" : "Extract recipe"}
      </button>
      <p className="mt-2 text-center text-sm text-muted">Uses the caption and any screenshots together.</p>

      {onManualCreate || onLoadSample ? (
        <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-4">
          {onManualCreate ? (
            <button
              type="button"
              disabled={busy}
              onClick={onManualCreate}
              className="h-11 flex-1 rounded-2xl bg-[#f6f1e8] px-3 text-sm font-semibold text-ink hover:bg-black/5"
            >
              Write recipe manually
            </button>
          ) : null}
          {onLoadSample ? (
            <button
              type="button"
              disabled={busy}
              onClick={onLoadSample}
              className="h-11 flex-1 rounded-2xl bg-[#e7f3ef] px-3 text-sm font-semibold text-herb hover:opacity-90"
            >
              Try a Sample Recipe
            </button>
          ) : null}
        </div>
      ) : null}
      {requestId ? (
        <p className="mt-3 text-center font-mono text-[11px] text-muted/80">
          Ref: {requestId.slice(0, 8)}
        </p>
      ) : null}
    </form>
  );
}
