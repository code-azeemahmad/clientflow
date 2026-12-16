"use client";

import { useListDocTypesQuery } from "@/lib/api/generated";

import type { DocTypeOption } from "./ItemFields";

/** The catalogue as select options, alphabetical, "Other" last. */
export function useDocTypeOptions(): {
  options: DocTypeOption[];
  error: unknown;
  isLoading: boolean;
} {
  const { data, error, isLoading } = useListDocTypesQuery();
  const options = (data?.items ?? [])
    .map((type) => ({ value: type.code, label: type.label }))
    .sort((a, b) =>
      a.value === "other"
        ? 1
        : b.value === "other"
          ? -1
          : a.label.localeCompare(b.label),
    );
  return { options, error, isLoading };
}
