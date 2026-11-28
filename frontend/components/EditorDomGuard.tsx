"use client";

import { useEffect } from "react";

type GuardWindow = Window & { __pantryStopEditorDomGuard?: () => void };

export function EditorDomGuard() {
  useEffect(() => {
    (window as GuardWindow).__pantryStopEditorDomGuard?.();
  }, []);
  return null;
}
