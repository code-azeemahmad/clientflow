"use client";

import { useEffect, useEffectEvent } from "react";

/** Typing, or answering a question such as "Delete this file?" (a `group`). */
const BUSY =
  "input:not([type=checkbox]), textarea, select, [contenteditable=true], [role=group]";

/** Single-key shortcuts for the page. Ignored while typing, in a dialog, or with a modifier. */
export function useShortcuts(
  on: boolean,
  /** Gets the key in lower case; true when it did something with it. */
  press: (key: string) => boolean,
) {
  const onPress = useEffectEvent(press);

  useEffect(() => {
    if (!on) return;
    function keydown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.repeat) return;
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey)
        return;
      if (event.target instanceof Element && event.target.closest(BUSY)) return;
      if (document.querySelector("dialog[open]")) return;
      // Or "r" would also be typed into the note it opens.
      if (onPress(event.key.toLowerCase())) event.preventDefault();
    }
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [on]);
}
