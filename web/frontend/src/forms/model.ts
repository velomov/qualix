/**
 * JSON Schema (the simple subset used by Qualix plugin options) → form model.
 *
 * Supported: string, integer/number, boolean, enum/const, array of scalars (tags), object with
 * scalar values (keyvalue), nested objects, anyOf/oneOf [T, null] (optional), `$defs`/`$ref`,
 * single-element allOf; UI hints `x-ui-*`, `format`, `writeOnly`. Anything else becomes a JSON
 * field.
 */
import type { JsonSchema, JsonSchemaType, JsonValue, OptionsSource } from "../api/types";

export type FieldKind = "string" | "number" | "integer" | "boolean" | "enum" | "tags" | "keyvalue" | "object" | "json";
export type ScalarKind = "string" | "number" | "integer" | "boolean";

export interface FieldModel {
  name: string;
  /** path from the form root */
  path: string[];
  kind: FieldKind;
  title: string;
  description?: string;
  default?: JsonValue;
  examples?: JsonValue[];
  required: boolean;
  nullable: boolean;
  group: string | null;
  order: number | null;
  /** position in `properties` */
  index: number;
  advanced: boolean;
  widget?: string;
  placeholder?: string;
  format?: string;
  /** password / writeOnly: never prefilled */
  secret: boolean;
  readOnly: boolean;
  optionsFrom?: OptionsSource;
  enumValues?: JsonValue[];
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  minLength?: number;
  maxLength?: number;
  pattern?: string;
  minItems?: number;
  maxItems?: number;
  /** tags: kind of the items */
  itemKind?: ScalarKind;
  /** tags: items restricted to these values */
  itemEnum?: JsonValue[];
  /** tags: a single string is accepted too (e.g. `files: glob or list`) */
  acceptsSingle?: boolean;
  /** keyvalue: kind of the values */
  valueKind?: ScalarKind;
  /** object: nested model */
  model?: FormModel;
}

export interface FieldSection {
  /** `x-ui-group`; null for ungrouped fields */
  name: string | null;
  fields: FieldModel[];
}

export interface FormModel {
  title?: string;
  description?: string;
  /** every field, in display order */
  fields: FieldModel[];
  sections: FieldSection[];
  /** fields marked `x-ui-advanced` (unless required), grouped the same way */
  advanced: FieldSection[];
  /** unknown keys are allowed (additionalProperties not false) */
  open: boolean;
}

const MAX_REF_DEPTH = 24;

function lookupRef(ref: string, root: JsonSchema): JsonSchema | undefined {
  if (!ref.startsWith("#/")) return undefined;
  let node: unknown = root;
  for (const raw of ref.slice(2).split("/")) {
    const part = raw.replace(/~1/g, "/").replace(/~0/g, "~");
    if (node && typeof node === "object" && part in (node as Record<string, unknown>)) {
      node = (node as Record<string, unknown>)[part];
    } else return undefined;
  }
  return node as JsonSchema;
}

/** Follows `$ref` (siblings override the target) and merges single-element `allOf`. */
export function resolveSchema(schema: JsonSchema, root: JsonSchema, depth = 0): JsonSchema {
  if (depth > MAX_REF_DEPTH) return schema;
  let current = schema;
  if (current.$ref) {
    const target = lookupRef(current.$ref, root);
    if (target) {
      const { $ref: _ref, ...rest } = current;
      current = { ...resolveSchema(target, root, depth + 1), ...rest };
    }
  }
  if (current.allOf && current.allOf.length >= 1) {
    const { allOf, ...rest } = current;
    let merged: JsonSchema = {};
    for (const part of allOf) merged = { ...merged, ...resolveSchema(part, root, depth + 1) };
    current = { ...merged, ...rest };
  }
  return current;
}

const isNullSchema = (s: JsonSchema) => s.type === "null" || (Array.isArray(s.type) && s.type.length === 1 && s.type[0] === "null");

interface Unwrapped {
  schema: JsonSchema;
  nullable: boolean;
  /** remaining alternatives when more than one non-null branch */
  alternatives: JsonSchema[];
}

const META_KEYS = [
  "title",
  "description",
  "default",
  "examples",
  "x-ui-group",
  "x-ui-order",
  "x-ui-advanced",
  "x-ui-widget",
  "x-ui-options-from",
  "x-ui-placeholder",
  "readOnly",
  "format",
  "writeOnly",
] as const;

function unwrap(schema: JsonSchema, root: JsonSchema): Unwrapped {
  const s = resolveSchema(schema, root);
  const branches = s.anyOf ?? s.oneOf;
  if (branches) {
    const resolved = branches.map((b) => resolveSchema(b, root));
    const nonNull = resolved.filter((b) => !isNullSchema(b));
    const nullable = nonNull.length < resolved.length;
    const meta: JsonSchema = {};
    for (const k of META_KEYS) if (s[k] !== undefined) (meta as Record<string, unknown>)[k] = s[k];
    if (nonNull.length === 1) {
      const inner = unwrap(nonNull[0] as JsonSchema, root);
      return { schema: { ...inner.schema, ...meta }, nullable: nullable || inner.nullable, alternatives: [] };
    }
    const { anyOf: _a, oneOf: _o, ...rest } = s;
    return { schema: rest, nullable, alternatives: nonNull };
  }
  if (Array.isArray(s.type)) {
    const types = s.type.filter((t) => t !== "null");
    const nullable = types.length < s.type.length;
    if (types.length === 1) return { schema: { ...s, type: types[0] }, nullable, alternatives: [] };
    return { schema: s, nullable, alternatives: types.map((t) => ({ type: t })) };
  }
  return { schema: s, nullable: false, alternatives: [] };
}

const SCALARS: ScalarKind[] = ["string", "number", "integer", "boolean"];

function scalarKind(s: JsonSchema | undefined, root: JsonSchema): ScalarKind | null {
  if (!s) return null;
  const u = unwrap(s, root);
  if (u.alternatives.length) return null;
  const t = u.schema.type as JsonSchemaType | undefined;
  if (t && (SCALARS as string[]).includes(t)) return t as ScalarKind;
  if (!t && u.schema.enum?.every((v) => typeof v === "string")) return "string";
  return null;
}

function titleOf(name: string): string {
  const words = name.replace(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function buildField(name: string, schema: JsonSchema, root: JsonSchema, required: boolean, index: number, parentPath: string[] = []): FieldModel {
  const { schema: s, nullable, alternatives } = unwrap(schema, root);
  const field: FieldModel = {
    name,
    path: [...parentPath, name],
    kind: "json",
    title: s.title ?? titleOf(name),
    description: s.description,
    default: s.default,
    examples: s.examples,
    required,
    nullable,
    group: s["x-ui-group"] ?? null,
    order: typeof s["x-ui-order"] === "number" ? s["x-ui-order"] : null,
    index,
    advanced: s["x-ui-advanced"] === true,
    widget: s["x-ui-widget"],
    placeholder: s["x-ui-placeholder"],
    format: s.format,
    secret: s.writeOnly === true || s.format === "password",
    readOnly: s.readOnly === true,
    optionsFrom: s["x-ui-options-from"],
    minimum: s.minimum,
    maximum: s.maximum,
    exclusiveMinimum: s.exclusiveMinimum,
    exclusiveMaximum: s.exclusiveMaximum,
    minLength: s.minLength,
    maxLength: s.maxLength,
    pattern: s.pattern,
    minItems: s.minItems,
    maxItems: s.maxItems,
  };

  if (alternatives.length) {
    // "a string or a list of strings" (e.g. parse.files)
    const str = alternatives.find((a) => a.type === "string");
    const arr = alternatives.find((a) => a.type === "array");
    if (alternatives.length === 2 && str && arr && scalarKind(arr.items, root) === "string") {
      const item = arr.items ? unwrap(arr.items, root).schema : {};
      field.kind = "tags";
      field.itemKind = "string";
      field.acceptsSingle = true;
      field.format ??= str.format ?? item.format;
      field.widget ??= str["x-ui-widget"] ?? arr["x-ui-widget"];
      field.optionsFrom ??= str["x-ui-options-from"] ?? arr["x-ui-options-from"];
    }
    return field;
  }

  if (s.const !== undefined) {
    field.kind = "enum";
    field.enumValues = [s.const];
    return field;
  }
  if (s.enum) {
    field.kind = "enum";
    field.enumValues = s.enum.filter((v) => v !== null);
    if (s.enum.includes(null)) field.nullable = true;
    return field;
  }
  const type = s.type as JsonSchemaType | undefined;
  switch (type) {
    case "string":
      field.kind = "string";
      break;
    case "integer":
    case "number":
      field.kind = type;
      break;
    case "boolean":
      field.kind = "boolean";
      break;
    case "array": {
      const kind = scalarKind(s.items, root);
      if (kind && kind !== "boolean") {
        const item = s.items ? unwrap(s.items, root).schema : {};
        field.kind = "tags";
        field.itemKind = kind;
        if (item.enum) field.itemEnum = item.enum;
        field.format ??= item.format;
        field.optionsFrom ??= item["x-ui-options-from"];
      }
      break;
    }
    case "object": {
      const hasProps = s.properties && Object.keys(s.properties).length > 0;
      const add = s.additionalProperties;
      if (field.widget === "keyvalue" || (!hasProps && add && typeof add === "object")) {
        const vk = add && typeof add === "object" ? scalarKind(add, root) : "string";
        if (vk || add === true || add === undefined) {
          field.kind = "keyvalue";
          field.valueKind = vk ?? "string";
        }
      } else if (hasProps) {
        field.kind = "object";
        field.model = buildFormModel(s, root, field.path);
      }
      break;
    }
    default:
      if (!type && s.properties) {
        field.kind = "object";
        field.model = buildFormModel(s, root, field.path);
      }
  }
  return field;
}

function sortFields(fields: FieldModel[]): FieldModel[] {
  return fields.slice().sort((a, b) => {
    const oa = a.order ?? Number.POSITIVE_INFINITY;
    const ob = b.order ?? Number.POSITIVE_INFINITY;
    if (oa !== ob) return oa - ob;
    return a.index - b.index;
  });
}

function sectionsOf(fields: FieldModel[]): FieldSection[] {
  const sections: FieldSection[] = [];
  const byName = new Map<string | null, FieldSection>();
  for (const f of fields) {
    let section = byName.get(f.group);
    if (!section) {
      section = { name: f.group, fields: [] };
      byName.set(f.group, section);
      sections.push(section);
    }
    section.fields.push(f);
  }
  // ungrouped fields first
  return sections.sort((a, b) => (a.name === null ? -1 : b.name === null ? 1 : 0));
}

export function buildFormModel(schema: JsonSchema, root: JsonSchema = schema, parentPath: string[] = []): FormModel {
  const s = resolveSchema(schema, root);
  const required = new Set(s.required ?? []);
  const fields = sortFields(
    Object.entries(s.properties ?? {}).map(([name, prop], index) => buildField(name, prop, root, required.has(name), index, parentPath)),
  );
  const isAdvanced = (f: FieldModel) => f.advanced && !f.required;
  return {
    title: s.title,
    description: s.description,
    fields,
    sections: sectionsOf(fields.filter((f) => !isAdvanced(f))),
    advanced: sectionsOf(fields.filter(isAdvanced)),
    open: s.additionalProperties !== false,
  };
}

/** Combines several object schemas (e.g. the common `parse` fields and a parser's options). */
export function mergeObjectSchemas(...schemas: JsonSchema[]): JsonSchema {
  const properties: Record<string, JsonSchema> = {};
  const required: string[] = [];
  const $defs: Record<string, JsonSchema> = {};
  const definitions: Record<string, JsonSchema> = {};
  for (const s of schemas) {
    Object.assign(properties, s.properties ?? {});
    required.push(...(s.required ?? []));
    Object.assign($defs, s.$defs ?? {});
    Object.assign(definitions, s.definitions ?? {});
  }
  return { type: "object", properties, required: [...new Set(required)], $defs, definitions, additionalProperties: false };
}
