/** Form values ↔ configuration values, and client-side validation (the server is authoritative). */
import type { JsonObject, JsonValue } from "../api/types";
import type { FieldModel, FormModel, ScalarKind } from "./model";

/** Form state: configuration values, plus strings typed into number fields until they parse. */
export type FormValues = { [key: string]: FormValue };
export type FormValue = JsonValue | undefined | FormValues;

export type FormErrors = Record<string, string>;

const VARIABLE = /\$\{[^}]+\}/;

/** `${...}` values are accepted as strings for any field (resolved by qualix). */
export function isVariable(value: unknown): boolean {
  return typeof value === "string" && VARIABLE.test(value);
}

export function isEmpty(value: unknown): boolean {
  return (
    value === undefined ||
    value === null ||
    value === "" ||
    (Array.isArray(value) && value.length === 0) ||
    (typeof value === "object" && !Array.isArray(value) && value !== null && Object.keys(value).length === 0)
  );
}

export const pathKey = (path: string[]) => path.join(".");

export function isObject(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Initial form values from an existing configuration node. Secrets are never prefilled. */
export function initialValues(model: FormModel, data: JsonObject | null | undefined): FormValues {
  const values: FormValues = {};
  const src = isObject(data) ? data : {};
  for (const f of model.fields) {
    const v = src[f.name];
    if (v === undefined) continue;
    if (f.secret && !isVariable(v)) continue;
    if (f.kind === "object" && f.model && isObject(v)) values[f.name] = initialValues(f.model, v);
    else if (f.kind === "tags" && typeof v === "string") values[f.name] = [v];
    else values[f.name] = v;
  }
  return values;
}

/** Values showing the schema defaults (read-only rendering, e.g. the plugin catalog). */
export function defaultValues(model: FormModel): FormValues {
  const values: FormValues = {};
  for (const f of model.fields) {
    if (f.kind === "object" && f.model) {
      const nested = defaultValues(f.model);
      if (Object.keys(nested).length) values[f.name] = nested;
    } else if (f.default !== undefined && f.default !== null) values[f.name] = f.default;
  }
  return values;
}

/** Secret fields that have a value in the configuration (shown as "set"). */
export function secretsSet(model: FormModel, data: JsonObject | null | undefined, prefix: string[] = []): Set<string> {
  const out = new Set<string>();
  const src = isObject(data) ? data : {};
  for (const f of model.fields) {
    const v = src[f.name];
    if (f.secret && v !== undefined && v !== null && v !== "" && !isVariable(v)) out.add(pathKey([...prefix, f.name]));
    if (f.kind === "object" && f.model && isObject(v)) secretsSet(f.model, v, [...prefix, f.name]).forEach((k) => out.add(k));
  }
  return out;
}

export function parseScalar(kind: ScalarKind, raw: string): JsonValue {
  const text = raw.trim();
  if (isVariable(raw)) return raw;
  if (kind === "integer" || kind === "number") {
    if (text === "") return raw;
    const n = Number(text);
    return Number.isFinite(n) ? n : raw;
  }
  if (kind === "boolean") {
    if (text === "true") return true;
    if (text === "false") return false;
    return raw;
  }
  return raw;
}

function outputField(f: FieldModel, v: FormValue, original: JsonValue | undefined): JsonValue | undefined {
  if (f.secret && (v === undefined || v === "")) return original;
  if (isEmpty(v)) return undefined;
  switch (f.kind) {
    case "integer":
    case "number":
      return typeof v === "string" ? parseScalar(f.kind, v) : (v as JsonValue);
    case "tags": {
      const items = (Array.isArray(v) ? v : [v]).map((x) =>
        typeof x === "string" && f.itemKind && f.itemKind !== "string" ? parseScalar(f.itemKind, x) : (x as JsonValue),
      );
      // keep the original form "files: one-glob" when a single string was given
      if (f.acceptsSingle && items.length === 1 && typeof original === "string") return items[0];
      return items;
    }
    case "keyvalue": {
      if (!isObject(v)) return v as JsonValue;
      const out: JsonObject = {};
      for (const [k, val] of Object.entries(v)) {
        if (!k) continue;
        out[k] = typeof val === "string" && f.valueKind && f.valueKind !== "string" ? parseScalar(f.valueKind, val) : (val as JsonValue);
      }
      return Object.keys(out).length ? out : undefined;
    }
    case "object": {
      if (!f.model || !isObject(v)) return v as JsonValue;
      const nested = toOutput(f.model, v as FormValues, isObject(original) ? original : undefined);
      return Object.keys(nested).length ? nested : undefined;
    }
    default:
      return v as JsonValue;
  }
}

/**
 * The configuration node to save: the original node (unknown keys kept) with the form's fields
 * set, or removed when emptied.
 */
export function toOutput(model: FormModel, values: FormValues, original?: JsonObject | null): JsonObject {
  const out: JsonObject = { ...(original ?? {}) };
  for (const f of model.fields) {
    const v = outputField(f, values[f.name], original?.[f.name]);
    if (v === undefined) delete out[f.name];
    else out[f.name] = v;
  }
  return out;
}

function checkScalar(kind: ScalarKind, v: unknown, f: Pick<FieldModel, "minimum" | "maximum" | "exclusiveMinimum" | "exclusiveMaximum">): string | null {
  if (isVariable(v)) return null;
  if (kind === "integer" || kind === "number") {
    const n = typeof v === "string" ? Number(v.trim()) : v;
    if (typeof n !== "number" || !Number.isFinite(n) || (typeof v === "string" && v.trim() === "")) return "Must be a number (or a ${variable})";
    if (kind === "integer" && !Number.isInteger(n)) return "Must be an integer";
    if (f.minimum !== undefined && n < f.minimum) return `Must be ≥ ${f.minimum}`;
    if (f.maximum !== undefined && n > f.maximum) return `Must be ≤ ${f.maximum}`;
    if (f.exclusiveMinimum !== undefined && n <= f.exclusiveMinimum) return `Must be > ${f.exclusiveMinimum}`;
    if (f.exclusiveMaximum !== undefined && n >= f.exclusiveMaximum) return `Must be < ${f.exclusiveMaximum}`;
    return null;
  }
  if (kind === "boolean") return typeof v === "boolean" ? null : "Must be true or false (or a ${variable})";
  return typeof v === "string" ? null : "Must be text";
}

export function validateField(f: FieldModel, v: FormValue, hasSecret = false): string | null {
  if (isEmpty(v)) {
    if (f.required && !(f.secret && hasSecret)) return "Required";
    return null;
  }
  if (f.readOnly) return null;
  switch (f.kind) {
    case "string": {
      if (typeof v !== "string") return "Must be text";
      if (isVariable(v)) return null;
      if (f.minLength !== undefined && v.length < f.minLength) return `At least ${f.minLength} characters`;
      if (f.maxLength !== undefined && v.length > f.maxLength) return `At most ${f.maxLength} characters`;
      if (f.pattern) {
        try {
          if (!new RegExp(f.pattern, "u").test(v)) return `Must match ${f.pattern}`;
        } catch {
          /* pattern not supported by JS: the server checks */
        }
      }
      if (f.format === "uri") {
        try {
          new URL(v);
        } catch {
          return "Must be a URL (e.g. https://host/path)";
        }
      }
      if (f.format === "regex") {
        try {
          new RegExp(v);
        } catch {
          return "Invalid regular expression";
        }
      }
      return null;
    }
    case "integer":
    case "number":
      return checkScalar(f.kind, v, f);
    case "boolean":
      return checkScalar("boolean", v, f);
    case "enum":
      if (isVariable(v)) return null;
      return (f.enumValues ?? []).some((e) => e === v) ? null : `Must be one of: ${(f.enumValues ?? []).join(", ")}`;
    case "tags": {
      const items = Array.isArray(v) ? v : [v];
      if (f.minItems !== undefined && items.length < f.minItems) return `At least ${f.minItems} item(s)`;
      if (f.maxItems !== undefined && items.length > f.maxItems) return `At most ${f.maxItems} item(s)`;
      for (const item of items) {
        const err = checkScalar(f.itemKind ?? "string", item, {});
        if (err) return `${String(item)}: ${err}`;
        if (f.itemEnum && !isVariable(item) && !f.itemEnum.includes(item as JsonValue)) return `${String(item)}: not allowed`;
      }
      return null;
    }
    case "keyvalue": {
      if (!isObject(v)) return "Must be a mapping";
      for (const [k, val] of Object.entries(v)) {
        if (!k.trim()) return "Empty key";
        const err = checkScalar(f.valueKind ?? "string", val, {});
        if (err) return `${k}: ${err}`;
      }
      return null;
    }
    default:
      return null;
  }
}

export function validateForm(model: FormModel, values: FormValues, secrets: Set<string> = new Set(), prefix: string[] = []): FormErrors {
  const errors: FormErrors = {};
  for (const f of model.fields) {
    const key = pathKey([...prefix, f.name]);
    const v = values[f.name];
    if (f.kind === "object" && f.model) {
      if (isObject(v)) Object.assign(errors, validateForm(f.model, v as FormValues, secrets, [...prefix, f.name]));
      else if (f.required) errors[key] = "Required";
      continue;
    }
    const err = validateField(f, v, secrets.has(key));
    if (err) errors[key] = err;
  }
  return errors;
}

/** `api_token` → `${env:API_TOKEN}` (suggested for secrets) */
export function envReference(name: string): string {
  return `\${env:${name.replace(/[^A-Za-z0-9]+/g, "_").toUpperCase()}}`;
}
