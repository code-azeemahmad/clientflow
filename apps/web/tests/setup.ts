import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// findBy*/waitFor wait 1 s by default; a stubbed API call plus a re-render can take longer
// on a loaded machine (e.g. `make check` next to `next dev`). Same assertions, more time.
configure({ asyncUtilTimeout: 3_000 });

afterEach(() => {
  cleanup();
});
