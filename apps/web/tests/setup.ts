import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// findBy*/waitFor wait 1 s by default; a stubbed API call plus a re-render can take longer
// on a loaded machine (e.g. `make check` next to `next dev`). Same assertions, more time.
configure({ asyncUtilTimeout: 3_000 });

// jsdom has <dialog> but not its modal methods. Some suites run without a DOM at all.
if (typeof HTMLDialogElement !== "undefined") {
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false;
  };
}

// jsdom lays nothing out, so it has no scrolling either.
if (typeof Element !== "undefined")
  Element.prototype.scrollIntoView ??= () => undefined;

afterEach(() => {
  cleanup();
});
