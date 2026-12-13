import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import Home from "@/app/page";

describe("Home page", () => {
  it("renders the product name as the only top-level heading", () => {
    render(<Home />);

    expect(
      screen.getByRole("heading", { level: 1, name: "ClientFlow" }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("describes what the product does", () => {
    render(<Home />);

    expect(screen.getByText(/document checklist/i)).toBeInTheDocument();
  });

  it("wraps content in a main landmark", () => {
    render(<Home />);

    expect(screen.getByRole("main")).toBeInTheDocument();
  });
});
