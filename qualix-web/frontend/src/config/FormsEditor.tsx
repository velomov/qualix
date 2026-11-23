import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Paper,
  ScrollArea,
  SegmentedControl,
  Select,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertTriangle, IconDeviceFloppy, IconInfoCircle, IconPlus, IconTrash } from "@tabler/icons-react";
import { api, errorMessage, isApiError } from "../api/client";
import { keys, useGraph, usePlugins, useProject } from "../api/queries";
import type { CheckDocument, ConfigDocument, JsonObject, JsonValue, OptionsSource, TaskDocument } from "../api/types";
import { beginOwnSave, rememberOwnEtag } from "../api/ownChanges";
import { buildFormModel } from "../forms/model";
import { initialValues, isObject, secretsSet, toOutput, validateForm, type FormErrors, type FormValues } from "../forms/values";
import { SchemaForm } from "../forms/SchemaForm";
import { useFileBrowser } from "../components/FileBrowser";
import { PluginIcon } from "../components/PluginIcon";
import { Empty, ErrorState, Loading } from "../components/states";
import { IssueList } from "./IssueList";
import { asEntries, fileContaining, getIn, parseTarget, tryParseConfig, type ConfigPath } from "./locate";
import { parseEntrySchema, sinkSchema } from "./schema";
import { EDIT_DENIED } from "../shell/permissions";

interface Props {
  canEdit: boolean;
  onDirty: (dirty: boolean) => void;
}

interface Located {
  file: ConfigDocument;
  /** the node in the file (undefined: not defined yet) */
  value: unknown;
  parsed: boolean;
}

function locate(files: ConfigDocument[], path: ConfigPath): Located | null {
  if (!files.length) return null;
  const parsed = files.map((f) => tryParseConfig(f.content, f.format));
  const index = fileContaining(parsed, path);
  const file = files[index] ?? files[0];
  if (!file) return null;
  return { file, value: getIn(parsed[index], path), parsed: parsed[index] !== undefined };
}

export function FormsEditor({ canEdit, onDirty }: Props) {
  const project = useProject();
  const graph = useGraph([]);
  const plugins = usePlugins();
  const [params, setParams] = useSearchParams();
  const node = params.get("node");
  const fileNames = project.data?.config_files ?? [];
  const files = useQueries({
    queries: fileNames.map((f, i) => ({
      queryKey: keys.config(i === 0 ? undefined : f),
      queryFn: () => api.config(i === 0 ? undefined : f),
      staleTime: Infinity,
    })),
  });
  const docs = files.map((q) => q.data).filter((d): d is ConfigDocument => !!d);
  const loading = project.isPending || graph.isPending || plugins.isPending || files.some((q) => q.isPending);
  const error = project.error ?? graph.error ?? plugins.error ?? files.find((q) => q.error)?.error;

  const setNode = (v: string | null) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        if (v) n.set("node", v);
        else n.delete("node");
        return n;
      },
      { replace: true },
    );

  if (loading) return <Loading label="Loading…" />;
  if (error) return <ErrorState error={error} />;
  const g = graph.data;
  if (!g) return null;

  const data = [
    { group: "Tasks", items: g.tasks.map((t) => ({ value: `task:${t.id}`, label: `${t.id}${t.parse.length ? ` (${t.parse.map((p) => p.with).join(", ")})` : ""}` })) },
    { group: "Sinks", items: g.sinks.map((s) => ({ value: `sink:${s.name}`, label: `${s.name} (${s.use})` })) },
  ];
  const task = node?.startsWith("task:") ? g.tasks.find((t) => t.id === node.slice(5)) : undefined;
  const sink = node?.startsWith("sink:") ? g.sinks.find((s) => s.name === node.slice(5)) : undefined;

  return (
    <Stack gap="sm" style={{ flex: 1, minHeight: 0 }}>
      <Group gap="xs">
        <Select
          w={420}
          size="xs"
          searchable
          placeholder="Choose a task (report parsing) or a sink"
          aria-label="Configuration node to edit"
          data={data}
          value={node}
          onChange={setNode}
          nothingFoundMessage="Nothing found"
        />
        {!canEdit && (
          <Badge color="gray" variant="light">
            read-only — {EDIT_DENIED}
          </Badge>
        )}
      </Group>
      {!node && <Empty title="Nothing selected">Pick a task to edit how its reports are parsed, or a sink to edit where results go.</Empty>}
      {task && <TaskParseForm key={task.id} task={task} docs={docs} canEdit={canEdit} onDirty={onDirty} />}
      {sink && <SinkForm key={sink.name} name={sink.name} docs={docs} canEdit={canEdit} onDirty={onDirty} />}
      {node && !task && !sink && <Alert color="orange">{node} is not in the configuration.</Alert>}
    </Stack>
  );
}

function useOptions(): (source: OptionsSource) => string[] {
  const graph = useGraph([]);
  const plugins = usePlugins();
  return useCallback(
    (source: OptionsSource) => {
      switch (source) {
        case "tasks":
          return graph.data?.tasks.map((t) => t.id) ?? [];
        case "components":
          return graph.data?.components.map((c) => c.name) ?? [];
        case "sinks":
          return graph.data?.sinks.map((s) => s.name) ?? [];
        case "parsers":
          return plugins.data?.parsers.map((p) => p.name) ?? [];
        default:
          return [];
      }
    },
    [graph.data, plugins.data],
  );
}

/** Saves one node with PATCH /config/node and refreshes what depends on it. */
function useNodeSaver() {
  const client = useQueryClient();
  const [check, setCheck] = useState<CheckDocument | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async (file: ConfigDocument, path: ConfigPath, value: JsonValue): Promise<boolean> => {
    setBusy(true);
    const done = beginOwnSave();
    try {
      const result = await api.patchConfigNode({ file: file.file, path, value, etag: file.etag });
      rememberOwnEtag(result.etag);
      setCheck(result.check);
      await client.invalidateQueries({ queryKey: keys.configAll });
      void client.invalidateQueries({ queryKey: keys.graphAll });
      void client.invalidateQueries({ queryKey: keys.check });
      notifications.show({ color: "green", title: "Saved", message: path.join(".") });
      return true;
    } catch (e) {
      if (isApiError(e, 422) && e.check) {
        setCheck(e.check);
        notifications.show({ color: "red", title: "Not saved: the result would be invalid", message: e.message });
      } else if (isApiError(e, 409)) {
        notifications.show({ color: "orange", title: "The file changed on the server", message: "Reloaded; check the values and save again." });
        await client.invalidateQueries({ queryKey: keys.configAll });
      } else notifications.show({ color: "red", title: "Save failed", message: errorMessage(e) });
      return false;
    } finally {
      done();
      setBusy(false);
    }
  };
  return { save, check, busy };
}

interface Entry {
  key: number;
  original: JsonObject;
  values: FormValues;
}

let entryKey = 0;

function TaskParseForm({ task, docs, canEdit, onDirty }: { task: TaskDocument; docs: ConfigDocument[]; canEdit: boolean } & Pick<Props, "onDirty">) {
  const plugins = usePlugins();
  const options = useOptions();
  const { browse, element: browser } = useFileBrowser();
  const target = useMemo(() => parseTarget(task), [task]);
  const [mode, setMode] = useState<"template" | "override">("template");
  const path = target.template && mode === "override" && target.overridePath ? target.overridePath : target.path;
  const located = useMemo(() => locate(docs, path), [docs, path]);
  // when overriding, start from the template's values
  const templateValue = useMemo(() => (target.template ? locate(docs, target.path)?.value : undefined), [docs, target]);
  const pluginTemplate = !!target.template && templateValue === undefined;
  const raw = located?.value ?? (mode === "override" ? templateValue : undefined);
  const fromSpec = located && !located.parsed;
  const rawWasList = Array.isArray(raw);

  const buildEntries = useCallback((): Entry[] => {
    const source = fromSpec ? asEntries(task.spec.parse ?? task.parse) : asEntries(raw);
    return source.map((o) => {
      const model = buildFormModel(parseEntrySchema(plugins.data, typeof o.with === "string" ? o.with : undefined));
      return { key: entryKey++, original: o, values: initialValues(model, o) };
    });
  }, [raw, fromSpec, task, plugins.data]);

  const [entries, setEntries] = useState<Entry[]>(buildEntries);
  const [initial, setInitial] = useState(() => JSON.stringify(buildEntries().map((e) => e.values)));
  const sourceKey = JSON.stringify(raw ?? null) + path.join(".");
  useEffect(() => {
    const next = buildEntries();
    setEntries(next);
    setInitial(JSON.stringify(next.map((e) => e.values)));
    // only when the underlying node changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceKey]);
  const [errors, setErrors] = useState<Record<number, FormErrors>>({});
  const { save, check, busy } = useNodeSaver();
  const dirty = JSON.stringify(entries.map((e) => e.values)) !== initial;
  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);

  const models = entries.map((e) => buildFormModel(parseEntrySchema(plugins.data, typeof e.values.with === "string" ? e.values.with : undefined)));
  const readOnly = !canEdit || pluginTemplate && mode === "template" || !located?.file.writable;

  const onSave = async () => {
    const errs: Record<number, FormErrors> = {};
    entries.forEach((e, i) => {
      const m = models[i];
      if (!m) return;
      const er = validateForm(m, e.values, secretsSet(m, e.original));
      if (Object.keys(er).length) errs[e.key] = er;
    });
    setErrors(errs);
    if (Object.keys(errs).length || !located) return;
    const out = entries.map((e, i) => toOutput(models[i] ?? buildFormModel({}), e.values, e.original));
    const value: JsonValue = out.length === 0 ? null : out.length === 1 && !rawWasList ? (out[0] as JsonObject) : out;
    if (await save(located.file, path, value)) setInitial(JSON.stringify(entries.map((e) => e.values)));
  };

  return (
    <Group align="flex-start" gap="sm" wrap="nowrap" style={{ flex: 1, minHeight: 0 }}>
      <ScrollArea style={{ flex: 1, height: "100%" }}>
        <Stack gap="sm" maw={760} pb="md">
          <Group justify="space-between">
            <Title order={3} size="h5" ff="monospace">
              {task.id} · parse
            </Title>
            <Text size="xs" c="dimmed" ff="monospace">
              {located?.file.file.split("/").pop()} : {path.join(".")}
            </Text>
          </Group>
          {target.template && (
            <Alert color="violet" p="xs" icon={<IconInfoCircle size={16} />}>
              <Stack gap={6}>
                <Text size="sm">
                  Defined in template <b>{target.template}</b>
                  {pluginTemplate ? " (shipped by a plugin, not in your files)" : ""}: changing it changes every component using the template.
                </Text>
                <SegmentedControl
                  size="xs"
                  value={mode}
                  onChange={(v) => setMode(v as "template" | "override")}
                  data={[
                    { value: "template", label: `Edit template ${target.template}`, disabled: pluginTemplate },
                    { value: "override", label: `Override in component ${target.component ?? ""}`, disabled: !target.overridePath },
                  ]}
                />
              </Stack>
            </Alert>
          )}
          {fromSpec && (
            <Alert color="orange" p="xs" icon={<IconAlertTriangle size={16} />}>
              This file could not be read in the browser; the values shown are the resolved ones (variables expanded).
            </Alert>
          )}
          {entries.length === 0 && (
            <Text size="sm" c="dimmed">
              This task parses no report.
            </Text>
          )}
          {entries.map((entry, i) => {
            const model = models[i];
            if (!model) return null;
            const parser = typeof entry.values.with === "string" ? entry.values.with : "";
            const ext = plugins.data?.parsers.find((p) => p.name === parser);
            return (
              <Card key={entry.key} withBorder padding="sm">
                <Group justify="space-between" mb="xs">
                  <Group gap={6}>
                    <PluginIcon name={ext?.icon} />
                    <Text fw={600}>{ext?.title ?? (parser || "New parser")}</Text>
                    {ext?.report_type && (
                      <Badge size="xs" variant="light">
                        {ext.report_type}
                      </Badge>
                    )}
                    {parser && !ext && (
                      <Badge size="xs" color="red">
                        unknown parser
                      </Badge>
                    )}
                  </Group>
                  {!readOnly && (
                    <Button
                      size="compact-xs"
                      variant="subtle"
                      color="red"
                      leftSection={<IconTrash size={12} />}
                      onClick={() => setEntries(entries.filter((e) => e.key !== entry.key))}
                    >
                      Remove
                    </Button>
                  )}
                </Group>
                {ext?.default_files && ext.default_files.length > 0 && (
                  <Text size="xs" c="dimmed" mb="xs">
                    Default files: {ext.default_files.join(", ")}
                  </Text>
                )}
                <SchemaForm
                  model={model}
                  values={entry.values}
                  onChange={(values) => setEntries(entries.map((e) => (e.key === entry.key ? { ...e, values } : e)))}
                  readOnly={readOnly}
                  errors={errors[entry.key]}
                  options={options}
                  browseFiles={browse}
                  secrets={secretsSet(model, entry.original)}
                />
              </Card>
            );
          })}
          {!readOnly && (
            <Group gap="xs">
              <Button
                variant="default"
                leftSection={<IconPlus size={14} />}
                onClick={() => setEntries([...entries, { key: entryKey++, original: {}, values: {} }])}
              >
                Add a parser
              </Button>
              <Button variant="default" disabled={!dirty} onClick={() => {
                const next = buildEntries();
                setEntries(next);
                setErrors({});
              }}>
                Revert
              </Button>
              <Button leftSection={<IconDeviceFloppy size={14} />} disabled={!dirty} loading={busy} onClick={() => void onSave()}>
                Save
              </Button>
            </Group>
          )}
          {readOnly && !canEdit && (
            <Tooltip label={EDIT_DENIED}>
              <Text size="xs" c="dimmed">
                Read-only.
              </Text>
            </Tooltip>
          )}
        </Stack>
      </ScrollArea>
      {check && (
        <Paper withBorder p="xs" w={320}>
          <IssueList check={check} />
        </Paper>
      )}
      {browser}
    </Group>
  );
}

function SinkForm({ name, docs, canEdit, onDirty }: { name: string; docs: ConfigDocument[]; canEdit: boolean } & Pick<Props, "onDirty">) {
  const plugins = usePlugins();
  const options = useOptions();
  const { browse, element: browser } = useFileBrowser();
  const path = useMemo<ConfigPath>(() => ["sinks", name], [name]);
  const located = useMemo(() => locate(docs, path), [docs, path]);
  const original = useMemo<JsonObject>(() => (isObject(located?.value) ? (located?.value as JsonObject) : {}), [located]);
  const [values, setValues] = useState<FormValues>({});
  const use = typeof values.use === "string" && values.use ? values.use : typeof original.use === "string" ? original.use : name;
  const model = useMemo(() => buildFormModel(sinkSchema(plugins.data, use)), [plugins.data, use]);
  const [initial, setInitial] = useState("{}");
  const sourceKey = JSON.stringify(original);
  useEffect(() => {
    const v = initialValues(model, original);
    setValues(v);
    setInitial(JSON.stringify(v));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceKey]);
  const [errors, setErrors] = useState<FormErrors>({});
  const { save, check, busy } = useNodeSaver();
  const dirty = JSON.stringify(values) !== initial;
  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);
  const ext = plugins.data?.sinks.find((s) => s.name === use);
  const secrets = secretsSet(model, original);
  const readOnly = !canEdit || !located?.file.writable;

  const onSave = async () => {
    const errs = validateForm(model, values, secrets);
    setErrors(errs);
    if (Object.keys(errs).length || !located) return;
    if (await save(located.file, path, toOutput(model, values, original))) setInitial(JSON.stringify(values));
  };

  return (
    <Group align="flex-start" gap="sm" wrap="nowrap" style={{ flex: 1, minHeight: 0 }}>
      <ScrollArea style={{ flex: 1, height: "100%" }}>
        <Stack gap="sm" maw={760} pb="md">
          <Group gap={6}>
            <PluginIcon name={ext?.icon} />
            <Title order={3} size="h5">
              Sink {name}
            </Title>
            <Badge size="xs" variant="light" color="grape">
              {use}
            </Badge>
          </Group>
          {ext?.description && (
            <Text size="sm" c="dimmed">
              {ext.description}
            </Text>
          )}
          {!ext && (
            <Alert color="orange" p="xs">
              Unknown sink plugin “{use}”.
            </Alert>
          )}
          {located?.value === undefined && (
            <Alert color="orange" p="xs">
              This sink is not defined in your files (it may come from a profile).
            </Alert>
          )}
          <Card withBorder padding="sm">
            <SchemaForm
              model={model}
              values={values}
              onChange={setValues}
              readOnly={readOnly}
              errors={errors}
              options={options}
              browseFiles={browse}
              secrets={secrets}
            />
          </Card>
          {!readOnly && (
            <Group gap="xs">
              <Button variant="default" disabled={!dirty} onClick={() => setValues(JSON.parse(initial) as FormValues)}>
                Revert
              </Button>
              <Button leftSection={<IconDeviceFloppy size={14} />} disabled={!dirty} loading={busy} onClick={() => void onSave()}>
                Save
              </Button>
            </Group>
          )}
        </Stack>
      </ScrollArea>
      {check && (
        <Paper withBorder p="xs" w={320}>
          <IssueList check={check} />
        </Paper>
      )}
      {browser}
    </Group>
  );
}
