/** Names for the generated OpenAPI types the SDK exposes. */

import type { components } from "./generated/openapi.js";

type Schemas = components["schemas"];

export type PromptVersionOut = Schemas["PromptVersionOut"];
export type PromptCreate = Schemas["PromptCreate"];
export type PromptList = Schemas["PromptList"];
export type PromptSummary = Schemas["PromptSummary"];
export type VersionList = Schemas["VersionList"];
export type TracePage = Schemas["TracePage"];
export type TraceSummary = Schemas["TraceSummary"];
export type TraceDetail = Schemas["TraceDetail"];
export type SpanOut = Schemas["Span"];
export type ScoreOut = Schemas["ScoreOut"];
export type DataSetCreate = Schemas["DataSetCreate"];
export type ManifestEntryIn = Schemas["ManifestEntryIn"];
export type VersionCreate = Schemas["VersionCreate"];
export type FilesCheck = Schemas["FilesCheck"];
export type TagSet = Schemas["TagSet"];
