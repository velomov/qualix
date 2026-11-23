import type { JsonSchema, PluginsDocument } from "../api/types";
import { mergeObjectSchemas } from "../forms/model";

/**
 * Replaces `$ref`s whose target does not exist by an unconstrained schema, so that the editor
 * does not report errors caused by an incomplete schema (seen: `#/$defs/TaskSpec` missing).
 */
export function sanitizeSchema(schema: JsonSchema): { schema: JsonSchema; missing: string[] } {
  const missing = new Set<string>();
  const exists = (ref: string) => {
    if (!ref.startsWith("#/")) return true;
    let node: unknown = schema;
    for (const part of ref.slice(2).split("/")) {
      if (node && typeof node === "object" && part in (node as Record<string, unknown>)) node = (node as Record<string, unknown>)[part];
      else return false;
    }
    return true;
  };
  const walk = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(walk);
    if (!value || typeof value !== "object") return value;
    const obj = value as Record<string, unknown>;
    if (typeof obj.$ref === "string" && !exists(obj.$ref)) {
      missing.add(obj.$ref);
      const { $ref: _ref, ...rest } = obj;
      return walk(rest);
    }
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(obj)) out[k] = walk(v);
    return out;
  };
  return { schema: walk(schema) as JsonSchema, missing: [...missing] };
}

/** Common fields of a `parse` entry (the parser's own options are merged in). */
export function parseCommonSchema(plugins: PluginsDocument | undefined): JsonSchema {
  return {
    type: "object",
    required: ["with"],
    properties: {
      with: {
        type: "string",
        title: "Parser",
        description: "Plugin reading the report files",
        "x-ui-options-from": "parsers",
        "x-ui-order": 1,
      },
      files: {
        anyOf: [
          { type: "string", format: "glob" },
          { type: "array", items: { type: "string", format: "glob" } },
        ],
        title: "Files",
        description: "Glob(s) of the report files; ${out} is the task's output directory. Empty: the parser's default files",
        "x-ui-order": 2,
      },
      required: {
        anyOf: [{ type: "boolean" }, { type: "null" }],
        title: "Required",
        description: "A missing report is an error (default: the parser's setting)",
        "x-ui-order": 3,
      },
      report_type: {
        anyOf: [{ type: "string", enum: (plugins?.report_types ?? []).map((r) => r.name) }, { type: "null" }],
        title: "Report type",
        description: "Override the parser's report type",
        "x-ui-advanced": true,
      },
    },
  };
}

export function parseEntrySchema(plugins: PluginsDocument | undefined, parser: string | undefined): JsonSchema {
  const common = parseCommonSchema(plugins);
  const ext = plugins?.parsers.find((p) => p.name === parser);
  if (!ext) return { ...common, additionalProperties: true };
  return mergeObjectSchemas(common, ext.options_schema);
}

export function sinkSchema(plugins: PluginsDocument | undefined, use: string | undefined): JsonSchema {
  const common: JsonSchema = {
    type: "object",
    properties: {
      use: {
        type: "string",
        title: "Plugin",
        description: "Sink plugin (default: the entry name)",
        enum: (plugins?.sinks ?? []).map((s) => s.name),
        "x-ui-order": 1,
      },
      when: {
        type: "string",
        title: "When",
        enum: ["run", "manual"],
        default: "run",
        description: "'run': at the end of every run that produced events; 'manual': only with 'qualix publish'",
        "x-ui-order": 2,
      },
      enabled: { type: "boolean", title: "Enabled", default: true, "x-ui-order": 3 },
    },
  };
  const ext = plugins?.sinks.find((s) => s.name === use);
  if (!ext) return { ...common, additionalProperties: true };
  return mergeObjectSchemas(common, ext.options_schema);
}
