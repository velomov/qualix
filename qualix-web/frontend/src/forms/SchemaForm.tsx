import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import {
  Accordion,
  ActionIcon,
  Autocomplete,
  Badge,
  Button,
  Fieldset,
  Group,
  PasswordInput,
  Select,
  Stack,
  Switch,
  TagsInput,
  Text,
  Textarea,
  TextInput,
  Tooltip,
} from "@mantine/core";
import { IconFolderOpen, IconKey, IconPlus, IconRestore, IconTrash, IconVariable } from "@tabler/icons-react";
import type { JsonValue, OptionsSource } from "../api/types";
import type { FieldModel, FieldSection, FormModel } from "./model";
import {
  envReference,
  isObject,
  isVariable,
  parseScalar,
  pathKey,
  type FormErrors,
  type FormValue,
  type FormValues,
} from "./values";

export interface FormContextValue {
  /** values for `x-ui-options-from` */
  options: (source: OptionsSource) => string[];
  /** opens the workspace file browser; calls `pick` with a path relative to the config dir */
  browseFiles?: (pick: (path: string) => void, opts: { directories: boolean }) => void;
  readOnly: boolean;
  errors: FormErrors;
  /** secret fields already set in the configuration */
  secrets: Set<string>;
}

const Ctx = createContext<FormContextValue>({ options: () => [], readOnly: false, errors: {}, secrets: new Set() });

export interface SchemaFormProps {
  model: FormModel;
  values: FormValues;
  onChange: (values: FormValues) => void;
  readOnly?: boolean;
  errors?: FormErrors;
  options?: (source: OptionsSource) => string[];
  browseFiles?: FormContextValue["browseFiles"];
  secrets?: Set<string>;
  /** rendered before the generated sections */
  children?: ReactNode;
}

export function SchemaForm({ model, values, onChange, readOnly = false, errors = {}, options, browseFiles, secrets, children }: SchemaFormProps) {
  const ctx: FormContextValue = { options: options ?? (() => []), browseFiles, readOnly, errors, secrets: secrets ?? new Set() };
  return (
    <Ctx.Provider value={ctx}>
      <Stack gap="sm">
        {children}
        <Sections model={model} values={values} onChange={onChange} />
      </Stack>
    </Ctx.Provider>
  );
}

function Sections({ model, values, onChange }: { model: FormModel; values: FormValues; onChange: (v: FormValues) => void }) {
  const set = (name: string, v: FormValue) => {
    const next = { ...values };
    if (v === undefined) delete next[name];
    else next[name] = v;
    onChange(next);
  };
  const renderSection = (section: FieldSection, i: number) => {
    const fields = section.fields.map((f) => <Field key={f.name} field={f} value={values[f.name]} onChange={(v) => set(f.name, v)} />);
    return section.name ? (
      <Fieldset key={section.name} legend={section.name} variant="default" p="sm">
        <Stack gap="xs">{fields}</Stack>
      </Fieldset>
    ) : (
      <Stack key={`_${i}`} gap="xs">
        {fields}
      </Stack>
    );
  };
  if (model.fields.length === 0) {
    return (
      <Text size="sm" c="dimmed">
        No options.
      </Text>
    );
  }
  return (
    <>
      {model.sections.map(renderSection)}
      {model.advanced.length > 0 && (
        <Accordion variant="contained" chevronPosition="left">
          <Accordion.Item value="advanced">
            <Accordion.Control>
              <Text size="sm" fw={600}>
                Advanced ({model.advanced.reduce((n, s) => n + s.fields.length, 0)})
              </Text>
            </Accordion.Control>
            <Accordion.Panel>
              <Stack gap="sm">{model.advanced.map(renderSection)}</Stack>
            </Accordion.Panel>
          </Accordion.Item>
        </Accordion>
      )}
    </>
  );
}

function fmt(v: JsonValue | undefined): string {
  if (v === undefined) return "";
  return typeof v === "string" ? v : JSON.stringify(v);
}

function helpText(f: FieldModel): ReactNode {
  const parts: string[] = [];
  if (f.description) parts.push(f.description);
  if (f.default !== undefined && f.default !== null && !f.secret) parts.push(`Default: ${fmt(f.default)}`);
  if (f.examples?.length) parts.push(`e.g. ${f.examples.map(fmt).join(", ")}`);
  return parts.length ? parts.join(" · ") : undefined;
}

function FieldLabel({ f, value }: { f: FieldModel; value: unknown }) {
  return (
    <Group gap={6} wrap="nowrap" component="span" style={{ display: "inline-flex" }}>
      <span>{f.title}</span>
      {isVariable(value) && (
        <Badge size="xs" variant="light" color="violet" leftSection={<IconVariable size={10} />}>
          variable
        </Badge>
      )}
      {f.format && f.format !== "password" && (
        <Text component="span" size="xs" c="dimmed">
          {f.format}
        </Text>
      )}
    </Group>
  );
}

interface FieldProps {
  field: FieldModel;
  value: FormValue;
  onChange: (value: FormValue) => void;
}

function ResetButton({ field: f, value, onChange }: FieldProps) {
  const { readOnly } = useContext(Ctx);
  if (readOnly || value === undefined || f.required) return null;
  return (
    <Tooltip label="Reset to default (remove from the configuration)">
      <ActionIcon size="sm" variant="subtle" color="gray" aria-label={`Reset ${f.title}`} onClick={() => onChange(undefined)}>
        <IconRestore size={14} />
      </ActionIcon>
    </Tooltip>
  );
}

export function Field(props: FieldProps) {
  const { field: f } = props;
  switch (f.kind) {
    case "boolean":
      return <BooleanField {...props} />;
    case "integer":
    case "number":
      return <NumberField {...props} />;
    case "enum":
      return <EnumField {...props} />;
    case "tags":
      return <TagsField {...props} />;
    case "keyvalue":
      return <KeyValueField {...props} />;
    case "object":
      return <ObjectField {...props} />;
    case "string":
      return f.secret ? <SecretField {...props} /> : <StringField {...props} />;
    default:
      return <JsonField {...props} />;
  }
}

function useFieldState(f: FieldModel) {
  const ctx = useContext(Ctx);
  return { ...ctx, error: ctx.errors[pathKey(f.path)], disabled: ctx.readOnly || f.readOnly };
}

function StringField({ field: f, value, onChange }: FieldProps) {
  const { options, browseFiles, error, disabled } = useFieldState(f);
  const text = typeof value === "string" ? value : value === undefined || value === null ? "" : JSON.stringify(value);
  const placeholder = f.placeholder ?? (f.default !== undefined && f.default !== null ? fmt(f.default) : undefined);
  const mono = f.widget === "code" || f.format === "glob" || f.format === "regex" || f.format === "path";
  const common = {
    label: <FieldLabel f={f} value={value} />,
    description: helpText(f),
    withAsterisk: f.required,
    error,
    placeholder,
    disabled,
    "aria-label": f.title,
  };
  const set = (v: string) => onChange(v === "" ? undefined : v);
  if (f.widget === "textarea" || f.widget === "code") {
    return (
      <Textarea
        {...common}
        autosize
        minRows={f.widget === "code" ? 4 : 2}
        maxRows={16}
        value={text}
        onChange={(e) => set(e.currentTarget.value)}
        styles={mono ? { input: { fontFamily: "var(--mantine-font-family-monospace)" } } : undefined}
      />
    );
  }
  const source = f.optionsFrom;
  const browse =
    browseFiles && !disabled && (f.format === "path" || source === "workspace-files") ? (
      <Tooltip label="Browse workspace files">
        <ActionIcon
          variant="subtle"
          aria-label={`Browse files for ${f.title}`}
          onClick={() => browseFiles((p) => onChange(p), { directories: f.format === "path" })}
        >
          <IconFolderOpen size={16} />
        </ActionIcon>
      </Tooltip>
    ) : null;
  const right = (
    <Group gap={2} wrap="nowrap">
      {browse}
      <ResetButton field={f} value={value} onChange={onChange} />
    </Group>
  );
  if (source && source !== "workspace-files") {
    return (
      <Autocomplete
        {...common}
        data={options(source)}
        value={text}
        onChange={set}
        rightSection={right}
        rightSectionWidth={browse ? 56 : 32}
      />
    );
  }
  return (
    <TextInput
      {...common}
      value={text}
      inputMode={f.format === "uri" ? "url" : undefined}
      onChange={(e) => set(e.currentTarget.value)}
      rightSection={right}
      rightSectionWidth={browse ? 56 : 32}
      styles={mono ? { input: { fontFamily: "var(--mantine-font-family-monospace)" } } : undefined}
    />
  );
}

function SecretField({ field: f, value, onChange }: FieldProps) {
  const { error, disabled, secrets } = useFieldState(f);
  const isSet = secrets.has(pathKey(f.path));
  const text = typeof value === "string" ? value : "";
  const ref = envReference(f.name);
  return (
    <Stack gap={4}>
      <PasswordInput
        label={<FieldLabel f={f} value={value} />}
        description={helpText(f)}
        withAsterisk={f.required}
        error={error}
        disabled={disabled}
        placeholder={isSet ? "•••••• (set — leave empty to keep it)" : ref}
        value={text}
        autoComplete="new-password"
        onChange={(e) => onChange(e.currentTarget.value === "" ? undefined : e.currentTarget.value)}
        visible={isVariable(text) ? true : undefined}
      />
      {!disabled && !isVariable(text) && (
        <Group gap="xs">
          <Button size="compact-xs" variant="light" leftSection={<IconKey size={12} />} onClick={() => onChange(ref)}>
            Use {ref}
          </Button>
          <Text size="xs" c="dimmed">
            Secrets should come from the environment, not the configuration file.
          </Text>
        </Group>
      )}
    </Stack>
  );
}

/** Text input that accepts numbers or `${variables}`. */
function NumberField({ field: f, value, onChange }: FieldProps) {
  const { error, disabled } = useFieldState(f);
  const text = value === undefined || value === null ? "" : typeof value === "string" ? value : String(value);
  const placeholder = f.placeholder ?? (f.default !== undefined && f.default !== null ? String(f.default) : undefined);
  const range = [
    f.minimum !== undefined ? `≥ ${f.minimum}` : null,
    f.maximum !== undefined ? `≤ ${f.maximum}` : null,
  ].filter(Boolean);
  return (
    <TextInput
      label={<FieldLabel f={f} value={value} />}
      description={[helpText(f), range.length ? range.join(", ") : null].filter(Boolean).join(" · ") || undefined}
      withAsterisk={f.required}
      error={error}
      disabled={disabled}
      placeholder={placeholder}
      inputMode={isVariable(text) ? "text" : "decimal"}
      value={text}
      onChange={(e) => {
        const raw = e.currentTarget.value;
        onChange(raw === "" ? undefined : parseScalar(f.kind === "integer" ? "integer" : "number", raw));
      }}
      rightSection={<ResetButton field={f} value={value} onChange={onChange} />}
    />
  );
}

function BooleanField({ field: f, value, onChange }: FieldProps) {
  const { error, disabled } = useFieldState(f);
  const [variableMode, setVariableMode] = useState(isVariable(value));
  useEffect(() => {
    if (isVariable(value)) setVariableMode(true);
  }, [value]);
  if (variableMode) {
    return (
      <TextInput
        label={<FieldLabel f={f} value={value} />}
        description={helpText(f)}
        error={error}
        disabled={disabled}
        value={typeof value === "string" ? value : ""}
        placeholder="${env:NAME}"
        onChange={(e) => onChange(e.currentTarget.value === "" ? undefined : parseScalar("boolean", e.currentTarget.value))}
        rightSection={
          !disabled && (
            <Tooltip label="Use a switch">
              <ActionIcon
                size="sm"
                variant="subtle"
                aria-label="Use a switch"
                onClick={() => {
                  setVariableMode(false);
                  if (isVariable(value)) onChange(undefined);
                }}
              >
                <IconRestore size={14} />
              </ActionIcon>
            </Tooltip>
          )
        }
      />
    );
  }
  const effective = typeof value === "boolean" ? value : f.default === true;
  return (
    <Stack gap={2}>
      <Group gap="xs" wrap="nowrap">
        <Switch
          label={<FieldLabel f={f} value={value} />}
          description={helpText(f)}
          checked={effective}
          disabled={disabled}
          error={error}
          onChange={(e) => onChange(e.currentTarget.checked)}
        />
        <ResetButton field={f} value={value} onChange={onChange} />
        {!disabled && (
          <Tooltip label="Use a ${variable}">
            <ActionIcon size="sm" variant="subtle" color="gray" aria-label={`Use a variable for ${f.title}`} onClick={() => setVariableMode(true)}>
              <IconVariable size={14} />
            </ActionIcon>
          </Tooltip>
        )}
      </Group>
    </Stack>
  );
}

function EnumField({ field: f, value, onChange }: FieldProps) {
  const { error, disabled } = useFieldState(f);
  const values = f.enumValues ?? [];
  const data = values.map((v) => ({ value: JSON.stringify(v), label: fmt(v) }));
  if (isVariable(value)) {
    return (
      <TextInput
        label={<FieldLabel f={f} value={value} />}
        description={helpText(f)}
        error={error}
        disabled={disabled}
        value={typeof value === "string" ? value : ""}
        onChange={(e) => onChange(e.currentTarget.value || undefined)}
      />
    );
  }
  return (
    <Select
      label={<FieldLabel f={f} value={value} />}
      description={helpText(f)}
      withAsterisk={f.required}
      error={error}
      disabled={disabled}
      data={data}
      value={value === undefined ? null : JSON.stringify(value)}
      placeholder={f.default !== undefined ? fmt(f.default) : "Select"}
      clearable={!f.required}
      allowDeselect={!f.required}
      onChange={(v) => onChange(v === null ? undefined : (JSON.parse(v) as JsonValue))}
    />
  );
}

function TagsField({ field: f, value, onChange }: FieldProps) {
  const { error, disabled, options, browseFiles } = useFieldState(f);
  const items = (Array.isArray(value) ? value : value === undefined || value === null ? [] : [value]).map((v) =>
    typeof v === "string" ? v : JSON.stringify(v),
  );
  const data = f.itemEnum ? f.itemEnum.map(fmt) : f.optionsFrom && f.optionsFrom !== "workspace-files" ? options(f.optionsFrom) : [];
  const set = (list: string[]) =>
    onChange(list.length === 0 ? undefined : list.map((x) => (f.itemKind && f.itemKind !== "string" ? parseScalar(f.itemKind, x) : x)));
  const browse =
    browseFiles && !disabled && (f.format === "path" || f.format === "glob" || f.optionsFrom === "workspace-files") ? (
      <Tooltip label="Add a workspace file">
        <ActionIcon
          variant="subtle"
          aria-label={`Browse files for ${f.title}`}
          onClick={() => browseFiles((p) => set([...items, p]), { directories: false })}
        >
          <IconFolderOpen size={16} />
        </ActionIcon>
      </Tooltip>
    ) : null;
  return (
    <TagsInput
      label={<FieldLabel f={f} value={undefined} />}
      description={[helpText(f), disabled ? null : "Enter or comma to add"].filter(Boolean).join(" · ")}
      withAsterisk={f.required}
      error={error}
      disabled={disabled}
      data={data}
      value={items}
      onChange={set}
      splitChars={[","]}
      clearable={!disabled}
      acceptValueOnBlur
      placeholder={f.placeholder ?? (f.default !== undefined && f.default !== null ? fmt(f.default) : undefined)}
      rightSection={browse}
      styles={f.format === "glob" || f.format === "path" ? { pill: { fontFamily: "var(--mantine-font-family-monospace)" } } : undefined}
    />
  );
}

function KeyValueField({ field: f, value, onChange }: FieldProps) {
  const { error, disabled } = useFieldState(f);
  const obj = isObject(value) ? value : {};
  const [rows, setRows] = useState<[string, string][]>(() => Object.entries(obj).map(([k, v]) => [k, fmt(v)]));
  // follow external changes (reset, reload)
  const external = JSON.stringify(obj);
  useEffect(() => {
    setRows((current) => {
      const mine = JSON.stringify(Object.fromEntries(current.filter(([k]) => k)));
      const theirs = JSON.stringify(Object.fromEntries(Object.entries(JSON.parse(external) as Record<string, JsonValue>).map(([k, v]) => [k, fmt(v)])));
      return mine === theirs ? current : Object.entries(JSON.parse(external) as Record<string, JsonValue>).map(([k, v]) => [k, fmt(v)]);
    });
  }, [external]);
  const commit = (next: [string, string][]) => {
    setRows(next);
    const out: FormValues = {};
    for (const [k, v] of next) if (k) out[k] = f.valueKind && f.valueKind !== "string" ? parseScalar(f.valueKind, v) : v;
    onChange(Object.keys(out).length ? out : undefined);
  };
  return (
    <Stack gap={4}>
      <Text size="sm" fw={500} component="div">
        <FieldLabel f={f} value={undefined} />
      </Text>
      {helpText(f) && (
        <Text size="xs" c="dimmed">
          {helpText(f)}
        </Text>
      )}
      {rows.map(([k, v], i) => (
        <Group key={i} gap="xs" wrap="nowrap">
          <TextInput
            size="xs"
            placeholder="key"
            aria-label={`${f.title} key ${i + 1}`}
            value={k}
            disabled={disabled}
            onChange={(e) => commit(rows.map((r, j) => (j === i ? [e.currentTarget.value, r[1]] : r)))}
            style={{ flex: 1 }}
          />
          <TextInput
            size="xs"
            placeholder={f.valueKind ?? "value"}
            aria-label={`${f.title} value ${i + 1}`}
            value={v}
            disabled={disabled}
            onChange={(e) => commit(rows.map((r, j) => (j === i ? [r[0], e.currentTarget.value] : r)))}
            style={{ flex: 1 }}
          />
          {!disabled && (
            <ActionIcon size="sm" variant="subtle" color="red" aria-label={`Remove ${k || "entry"}`} onClick={() => commit(rows.filter((_, j) => j !== i))}>
              <IconTrash size={14} />
            </ActionIcon>
          )}
        </Group>
      ))}
      {rows.length === 0 && disabled && (
        <Text size="xs" c="dimmed">
          (empty)
        </Text>
      )}
      {!disabled && (
        <Button size="compact-xs" variant="subtle" leftSection={<IconPlus size={12} />} onClick={() => setRows([...rows, ["", ""]])} w="fit-content">
          Add entry
        </Button>
      )}
      {error && (
        <Text size="xs" c="red">
          {error}
        </Text>
      )}
    </Stack>
  );
}

function ObjectField({ field: f, value, onChange }: FieldProps) {
  if (!f.model) return <JsonField field={f} value={value} onChange={onChange} />;
  const obj = isObject(value) ? (value as FormValues) : {};
  return (
    <Fieldset legend={f.title} p="sm">
      {f.description && (
        <Text size="xs" c="dimmed" mb="xs">
          {f.description}
        </Text>
      )}
      <Sections model={f.model} values={obj} onChange={(v) => onChange(Object.keys(v).length ? v : undefined)} />
    </Fieldset>
  );
}

function JsonField({ field: f, value, onChange }: FieldProps) {
  const { error, disabled } = useFieldState(f);
  const [text, setText] = useState(value === undefined ? "" : JSON.stringify(value, null, 2));
  const [parseError, setParseError] = useState<string | null>(null);
  return (
    <Textarea
      label={<FieldLabel f={f} value={value} />}
      description={[helpText(f), "JSON"].filter(Boolean).join(" · ")}
      withAsterisk={f.required}
      error={parseError ?? error}
      disabled={disabled}
      autosize
      minRows={2}
      value={text}
      styles={{ input: { fontFamily: "var(--mantine-font-family-monospace)" } }}
      onChange={(e) => setText(e.currentTarget.value)}
      onBlur={() => {
        if (text.trim() === "") {
          setParseError(null);
          onChange(undefined);
          return;
        }
        try {
          onChange(JSON.parse(text) as JsonValue);
          setParseError(null);
        } catch {
          // a bare word is taken as a string (e.g. a ${variable})
          if (isVariable(text)) {
            onChange(text);
            setParseError(null);
          } else setParseError("Invalid JSON");
        }
      }}
    />
  );
}
