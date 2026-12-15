"use client";

import { useCallback, type ReactNode } from "react";

/**
 * A page's h1. With `focus`, it takes focus when it appears: when a form is replaced by a
 * result ("Check your email"), focus would otherwise fall back to <body> and screen readers
 * would not announce the change.
 */
export function PageHeading({
  children,
  focus = false,
}: {
  children: ReactNode;
  focus?: boolean;
}) {
  const focusOnMount = useCallback(
    (element: HTMLHeadingElement | null) => {
      if (focus) element?.focus();
    },
    [focus],
  );
  return (
    <h1
      ref={focusOnMount}
      tabIndex={focus ? -1 : undefined}
      className="text-2xl font-semibold focus:outline-none"
    >
      {children}
    </h1>
  );
}
