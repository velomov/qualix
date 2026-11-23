import { describe, expect, it } from "vitest";
import type { JsonSchema, PluginsDocument } from "../api/types";
import fixture from "./__fixtures__/plugins.json";
import { buildFormModel, mergeObjectSchemas, resolveSchema, type FieldModel, type FormModel } from "./model";
import { defaultValues, envReference, initialValues, isVariable, secretsSet, toOutput, validateField, validateForm } from "./values";
import { parseEntrySchema, sanitizeSchema, sinkSchema } from "../config/schema";

const plugins = fixture as unknown as PluginsDocument;
const schemaOf = (kind: "parsers" | "sinks", name: string) => {
  const ext = plugins[kind].find((e) => e.name === name);
  if (!ext) throw new Error(name);
  return ext.options_schema;
};
const field = (model: FormModel, name: string): FieldModel => {
  const f = model.fields.find((x) => x.name === name);
  if (!f) throw new Error(`no field ${name}`);
  return f;
};

describe("form model from the real plugin schemas", () => {
  const confluence = buildFormModel(schemaOf("sinks", "confluence"));

  it("maps types and hints", () => {
    expect(field(confluence, "server_url")).toMatchObject({ kind: "string", format: "uri", required: true, group: "Connection", order: 1, placeholder: "https://example.atlassian.net/wiki" });
    expect(field(confluence, "api_token")).toMatchObject({ kind: "string", secret: true, nullable: true, required: false });
    expect(field(confluence, "timeout")).toMatchObject({ kind: "integer", minimum: 1, default: 60, advanced: true });
    expect(field(confluence, "preview")).toMatchObject({ kind: "boolean", default: false });
    expect(field(confluence, "components")).toMatchObject({ kind: "tags", itemKind: "string", optionsFrom: "components" });
    expect(field(confluence, "report_file")).toMatchObject({ kind: "string", nullable: true, format: "path", minLength: 1 });
    expect(field(confluence, "parent_page_id").pattern).toBe("^[0-9]+$");
  });

  it("orders fields by x-ui-order then declaration, groups by first appearance, advanced apart", () => {
    expect(confluence.sections.map((s) => s.name)).toEqual(["Connection", "Pages", "Behaviour"]);
    expect(confluence.sections[0]?.fields.map((f) => f.name)).toEqual(["server_url", "space_key", "parent_page_id", "server_user", "api_token"]);
    expect(confluence.advanced.map((s) => s.name)).toEqual(["Source", "Behaviour"]);
    expect(confluence.advanced.flatMap((s) => s.fields).every((f) => f.advanced)).toBe(true);
  });

  it("handles keyvalue, tags and empty option sets", () => {
    const lizard = buildFormModel(schemaOf("parsers", "lizard"));
    expect(field(lizard, "thresholds")).toMatchObject({ kind: "keyvalue", valueKind: "integer" });
    const cppcheck = buildFormModel(schemaOf("parsers", "cppcheck"));
    expect(field(cppcheck, "exclude_rules")).toMatchObject({ kind: "tags" });
    expect(buildFormModel(schemaOf("parsers", "junit")).fields).toHaveLength(0);
    const store = buildFormModel(schemaOf("sinks", "store"));
    expect(field(store, "target")).toMatchObject({ required: true, placeholder: ".qualix/history.json" });
  });

  it("builds every plugin schema without falling back to raw JSON fields", () => {
    for (const ext of [...plugins.parsers, ...plugins.sinks]) {
      const model = buildFormModel(ext.options_schema);
      for (const f of model.fields) expect([ext.name, f.name, f.kind]).not.toContain("json");
    }
  });
});

describe("$ref, $defs, nesting, enums", () => {
  const schema: JsonSchema = {
    $defs: {
      Level: { type: "string", enum: ["info", "warning", "error"], title: "Level" },
      Retry: {
        type: "object",
        properties: { count: { type: "integer", minimum: 0 }, delay: { type: "number", "x-ui-advanced": true } },
        required: ["count"],
      },
    },
    type: "object",
    properties: {
      level: { $ref: "#/$defs/Level", description: "How loud" },
      retry: { anyOf: [{ $ref: "#/$defs/Retry" }, { type: "null" }] },
      mode: { const: "fast" },
      files: { anyOf: [{ type: "string" }, { type: "array", items: { type: "string" } }] },
      body: { type: "string", "x-ui-widget": "textarea" },
      weird: { anyOf: [{ type: "integer" }, { type: "object" }] },
    },
  };
  const model = buildFormModel(schema);

  it("resolves references with sibling overrides", () => {
    expect(resolveSchema({ $ref: "#/$defs/Level", title: "X" }, schema).title).toBe("X");
    expect(field(model, "level")).toMatchObject({ kind: "enum", enumValues: ["info", "warning", "error"], description: "How loud" });
  });
  it("nests objects and unwraps optional anyOf", () => {
    const retry = field(model, "retry");
    expect(retry).toMatchObject({ kind: "object", nullable: true });
    expect(retry.model?.fields.map((f) => [f.name, f.kind, f.required])).toEqual([
      ["count", "integer", true],
      ["delay", "number", false],
    ]);
    expect(retry.model?.advanced[0]?.fields[0]?.name).toBe("delay");
    expect(retry.model?.fields[0]?.path).toEqual(["retry", "count"]);
  });
  it("supports const, string-or-list, widgets and falls back to JSON", () => {
    expect(field(model, "mode")).toMatchObject({ kind: "enum", enumValues: ["fast"] });
    expect(field(model, "files")).toMatchObject({ kind: "tags", acceptsSingle: true });
    expect(field(model, "body")).toMatchObject({ kind: "string", widget: "textarea" });
    expect(field(model, "weird").kind).toBe("json");
  });
  it("merges schemas", () => {
    const merged = buildFormModel(mergeObjectSchemas({ type: "object", properties: { a: { type: "string" } }, required: ["a"] }, schema));
    expect(merged.fields[0]?.name).toBe("a");
    expect(field(merged, "level").kind).toBe("enum");
  });
});

describe("values", () => {
  const confluence = buildFormModel(schemaOf("sinks", "confluence"));
  const original = { use: "confluence", server_url: "https://x/wiki", space_key: "QA", parent_page_id: "1", api_token: "hunter2", custom: 1 };

  it("never prefills secrets, but reports them as set", () => {
    const v = initialValues(confluence, original);
    expect(v.api_token).toBeUndefined();
    expect(v.server_url).toBe("https://x/wiki");
    expect(secretsSet(confluence, original).has("api_token")).toBe(true);
    expect(initialValues(confluence, { api_token: "${env:TOKEN}" }).api_token).toBe("${env:TOKEN}");
  });

  it("keeps unknown keys and untouched secrets, removes emptied fields", () => {
    const out = toOutput(confluence, { server_url: "https://y/wiki", space_key: "", parent_page_id: "1", timeout: "30" }, original);
    expect(out).toEqual({ use: "confluence", server_url: "https://y/wiki", parent_page_id: "1", api_token: "hunter2", custom: 1, timeout: 30 });
  });

  it("keeps variables as strings in number fields", () => {
    expect(toOutput(confluence, { timeout: "${env:T}" }, {})).toEqual({ timeout: "${env:T}" });
  });

  it("writes a single file glob back as a string when it was one", () => {
    const model = buildFormModel(parseEntrySchema(plugins, "junit"));
    expect(toOutput(model, { with: "junit", files: ["${out}/a.xml"] }, { with: "junit", files: "${out}/old.xml" })).toEqual({ with: "junit", files: "${out}/a.xml" });
    expect(toOutput(model, { with: "junit", files: ["a", "b"] }, { with: "junit", files: "x" })).toEqual({ with: "junit", files: ["a", "b"] });
    expect(initialValues(model, { with: "junit", files: "x.xml" }).files).toEqual(["x.xml"]);
  });

  it("converts keyvalue values to the schema type", () => {
    const lizard = buildFormModel(schemaOf("parsers", "lizard"));
    expect(toOutput(lizard, { thresholds: { nloc: "50", ccn: "${env:C}" } }, {})).toEqual({ thresholds: { nloc: 50, ccn: "${env:C}" } });
  });

  it("shows defaults for read-only rendering", () => {
    expect(defaultValues(confluence)).toMatchObject({ page_title: "Qualix test dashboard", timeout: 60, full_width: true });
    expect(defaultValues(confluence).report_file).toBeUndefined();
  });

  it("suggests environment references for secrets", () => {
    expect(envReference("api_token")).toBe("${env:API_TOKEN}");
    expect(isVariable("${env:X}")).toBe(true);
    expect(isVariable("plain")).toBe(false);
  });
});

describe("validation", () => {
  const confluence = buildFormModel(schemaOf("sinks", "confluence"));
  it("checks required fields, patterns, formats and ranges", () => {
    const errors = validateForm(confluence, { server_url: "not a url", parent_page_id: "12a", timeout: 0 });
    expect(errors).toMatchObject({ space_key: "Required", server_url: expect.stringContaining("URL"), parent_page_id: expect.stringContaining("match"), timeout: "Must be ≥ 1" });
    expect(validateForm(confluence, { server_url: "https://x/wiki", space_key: "QA", parent_page_id: "12", timeout: 5 })).toEqual({});
  });
  it("accepts ${...} variables for any type", () => {
    expect(validateForm(confluence, { server_url: "${env:URL}", space_key: "QA", parent_page_id: "${env:P}", timeout: "${env:T}", preview: "${env:B}" })).toEqual({});
  });
  it("rejects bad numbers, booleans and enum values", () => {
    expect(validateField(field(confluence, "timeout"), "abc")).toContain("number");
    expect(validateField(field(confluence, "timeout"), 1.5)).toBe("Must be an integer");
    expect(validateField(field(confluence, "preview"), "yes")).toContain("true or false");
    const sink = buildFormModel(sinkSchema(plugins, "store"));
    expect(validateField(field(sink, "when"), "sometimes")).toContain("one of");
    expect(validateField(field(sink, "when"), "manual")).toBeNull();
  });
  it("does not require a secret that is already set", () => {
    const model = buildFormModel({ type: "object", required: ["token"], properties: { token: { type: "string", writeOnly: true } } });
    expect(validateForm(model, {})).toEqual({ token: "Required" });
    expect(validateForm(model, {}, new Set(["token"]))).toEqual({});
  });
  it("validates keyvalue values", () => {
    const lizard = buildFormModel(schemaOf("parsers", "lizard"));
    expect(validateField(field(lizard, "thresholds"), { nloc: "x" })).toContain("nloc");
  });
});

describe("configuration schema helpers", () => {
  it("removes dangling $refs", () => {
    const { schema, missing } = sanitizeSchema({ $defs: { A: { type: "string" } }, properties: { a: { $ref: "#/$defs/A" }, b: { $ref: "#/$defs/Missing", title: "B" } } });
    expect(missing).toEqual(["#/$defs/Missing"]);
    expect(schema.properties?.a?.$ref).toBe("#/$defs/A");
    expect(schema.properties?.b).toEqual({ title: "B" });
  });
  it("builds the parse entry form: common fields first, then the parser's options", () => {
    const model = buildFormModel(parseEntrySchema(plugins, "gcov"));
    expect(model.fields.slice(0, 3).map((f) => f.name)).toEqual(["with", "files", "required"]);
    expect(field(model, "with")).toMatchObject({ required: true, optionsFrom: "parsers" });
    expect(field(model, "coverage_root").format).toBe("path");
    expect(field(model, "report_type").enumValues).toContain("coverage");
  });
});
