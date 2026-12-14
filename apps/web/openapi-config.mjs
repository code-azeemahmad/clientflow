// @ts-check
// RTK Query codegen (`make openapi`): contracts/openapi.json -> src/lib/api/generated.ts.
// A .mjs config (type-checked via JSDoc) because the codegen CLI loads .ts configs only through
// esbuild-runner or ts-node, which are not project dependencies (docs/tech-stack.md).

/** @type {import("@rtk-query/codegen-openapi").ConfigFile} */
const config = {
  schemaFile: "../../contracts/openapi.json",
  apiFile: "./src/lib/api/baseApi.ts",
  apiImport: "baseApi",
  outputFile: "./src/lib/api/generated.ts",
  exportName: "api",
  hooks: { queries: true, lazyQueries: true, mutations: true },
  tag: true, // OpenAPI tags become RTK Query tag types (providesTags/invalidatesTags)
};

export default config;
