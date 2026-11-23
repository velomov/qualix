import { useMemo, useState } from "react";
import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Card,
  Code,
  CopyButton,
  Drawer,
  Group,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconCheck, IconCopy, IconExternalLink, IconSearch } from "@tabler/icons-react";
import { stringify } from "yaml";
import { usePlugins } from "../api/queries";
import type { ExtensionInfo, JsonObject, PluginsDocument } from "../api/types";
import { PluginIcon } from "../components/PluginIcon";
import { Empty, ErrorState, Loading } from "../components/states";
import { buildFormModel } from "../forms/model";
import { defaultValues } from "../forms/values";
import { SchemaForm } from "../forms/SchemaForm";

/** An example as the YAML block to paste into the configuration. */
export function exampleYaml(ext: ExtensionInfo, example: JsonObject): string {
  if (ext.kind === "parser") return stringify({ parse: example }).trimEnd();
  const name = typeof example.use === "string" ? example.use : ext.name;
  return stringify({ sinks: { [name]: example } }).trimEnd();
}

function Snippet({ text }: { text: string }) {
  return (
    <div style={{ position: "relative" }}>
      <Code block>{text}</Code>
      <CopyButton value={text} timeout={1500}>
        {({ copied, copy }) => (
          <Tooltip label={copied ? "Copied" : "Copy"}>
            <ActionIcon
              variant="default"
              size="sm"
              onClick={copy}
              aria-label="Copy the snippet"
              style={{ position: "absolute", top: 6, right: 6 }}
              color={copied ? "green" : undefined}
            >
              {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
            </ActionIcon>
          </Tooltip>
        )}
      </CopyButton>
    </div>
  );
}

function ExtensionDetail({ ext }: { ext: ExtensionInfo }) {
  const model = useMemo(() => buildFormModel(ext.options_schema), [ext]);
  const values = useMemo(() => defaultValues(model), [model]);
  return (
    <Stack gap="md">
      <Group gap="sm">
        <PluginIcon name={ext.icon} size={28} />
        <div>
          <Text fw={700}>{ext.title || ext.name}</Text>
          <Text size="sm" c="dimmed" ff="monospace">
            {ext.kind === "parser" ? `with: ${ext.name}` : `use: ${ext.name}`}
          </Text>
        </div>
      </Group>
      {ext.description && <Text size="sm">{ext.description}</Text>}
      <Table withRowBorders={false} verticalSpacing={2}>
        <Table.Tbody>
          <Table.Tr>
            <Table.Th w={140}>Category</Table.Th>
            <Table.Td>{ext.category}</Table.Td>
          </Table.Tr>
          {ext.report_type && (
            <Table.Tr>
              <Table.Th>Report type</Table.Th>
              <Table.Td>
                <Code>{ext.report_type}</Code>
              </Table.Td>
            </Table.Tr>
          )}
          {ext.default_files && ext.default_files.length > 0 && (
            <Table.Tr>
              <Table.Th>Default files</Table.Th>
              <Table.Td>
                <Group gap={4}>
                  {ext.default_files.map((f) => (
                    <Code key={f}>{f}</Code>
                  ))}
                </Group>
              </Table.Td>
            </Table.Tr>
          )}
          {ext.kind === "parser" && (
            <Table.Tr>
              <Table.Th>Files required</Table.Th>
              <Table.Td>{ext.files_required ? "yes" : "no"}</Table.Td>
            </Table.Tr>
          )}
          {ext.docs_url && (
            <Table.Tr>
              <Table.Th>Documentation</Table.Th>
              <Table.Td>
                <Anchor href={ext.docs_url} target="_blank" rel="noreferrer" size="sm">
                  {ext.docs_url} <IconExternalLink size={12} />
                </Anchor>
              </Table.Td>
            </Table.Tr>
          )}
        </Table.Tbody>
      </Table>
      <div>
        <Title order={3} size="h6" mb="xs">
          Examples
        </Title>
        {ext.examples.length === 0 ? (
          <Text size="sm" c="dimmed">
            No example.
          </Text>
        ) : (
          <Stack gap="xs">
            {ext.examples.map((ex, i) => (
              <Snippet key={i} text={exampleYaml(ext, ex)} />
            ))}
          </Stack>
        )}
      </div>
      <div>
        <Title order={3} size="h6" mb="xs">
          Options
        </Title>
        <SchemaForm model={model} values={values} onChange={() => undefined} readOnly />
      </div>
    </Stack>
  );
}

function ExtensionCard({ ext, onOpen }: { ext: ExtensionInfo; onOpen: () => void }) {
  return (
    <Card withBorder padding="sm" component="button" type="button" onClick={onOpen} aria-label={`${ext.title || ext.name}: show details`} style={{ textAlign: "left" }}>
      <Group gap="sm" wrap="nowrap" align="flex-start">
        <PluginIcon name={ext.icon} size={26} />
        <Stack gap={2} style={{ minWidth: 0, flex: 1 }}>
          <Group gap={6} wrap="nowrap" justify="space-between">
            <Text fw={600} truncate>
              {ext.title || ext.name}
            </Text>
            <Badge size="xs" variant="light" color={ext.kind === "parser" ? "blue" : "grape"}>
              {ext.kind}
            </Badge>
          </Group>
          <Text size="xs" ff="monospace" c="dimmed">
            {ext.name}
            {ext.report_type ? ` → ${ext.report_type}` : ""}
          </Text>
          <Text size="sm" lineClamp={2}>
            {ext.description}
          </Text>
          {ext.default_files && ext.default_files.length > 0 && (
            <Text size="xs" c="dimmed" truncate>
              Files: {ext.default_files.join(", ")}
            </Text>
          )}
        </Stack>
      </Group>
    </Card>
  );
}

function groupByCategory(doc: PluginsDocument, query: string): [string, ExtensionInfo[]][] {
  const q = query.trim().toLowerCase();
  const all = [...doc.parsers, ...doc.sinks].filter(
    (e) => !q || [e.name, e.title, e.description, e.category, e.report_type ?? ""].some((s) => s?.toLowerCase().includes(q)),
  );
  const groups = new Map<string, ExtensionInfo[]>();
  for (const e of all) {
    const list = groups.get(e.category || "other") ?? [];
    list.push(e);
    groups.set(e.category || "other", list);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

export default function PluginsPage() {
  const plugins = usePlugins();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<ExtensionInfo | null>(null);

  if (plugins.isPending) return <Loading label="Loading plugins…" />;
  if (plugins.isError) return <ErrorState error={plugins.error} title="Cannot load the plugins" retry={() => void plugins.refetch()} />;
  const doc = plugins.data;
  const groups = groupByCategory(doc, query);

  return (
    <Stack gap="md" style={{ overflow: "auto" }}>
      <Group justify="space-between">
        <Title order={2} size="h4">
          Plugins
        </Title>
        <TextInput
          size="xs"
          w={260}
          placeholder="Search parsers and sinks"
          aria-label="Search parsers and sinks"
          leftSection={<IconSearch size={14} />}
          value={query}
          onChange={(e) => setQuery(e.currentTarget.value)}
        />
      </Group>
      {doc.load_errors.length > 0 && (
        <Alert color="red" title="Plugins that could not be loaded">
          <Stack gap={2}>
            {doc.load_errors.map((e, i) => (
              <Text key={i} size="sm" ff="monospace">
                {typeof e === "string" ? e : JSON.stringify(e)}
              </Text>
            ))}
          </Stack>
        </Alert>
      )}
      {groups.length === 0 && <Empty title="No plugin matches" />}
      {groups.map(([category, list]) => (
        <section key={category} aria-labelledby={`cat-${category}`}>
          <Title order={3} size="h6" tt="capitalize" mb="xs" id={`cat-${category}`}>
            {category}
          </Title>
          <SimpleGrid cols={{ base: 2, lg: 3, xl: 4 }} spacing="sm">
            {list.map((ext) => (
              <ExtensionCard key={`${ext.kind}:${ext.name}`} ext={ext} onOpen={() => setOpen(ext)} />
            ))}
          </SimpleGrid>
        </section>
      ))}
      <SimpleGrid cols={2} spacing="md">
        <div>
          <Title order={3} size="h6" mb="xs">
            Report types
          </Title>
          <Table withTableBorder striped>
            <Table.Tbody>
              {doc.report_types.map((r) => (
                <Table.Tr key={r.name}>
                  <Table.Td>
                    <Code>{r.name}</Code>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm">{r.description || "–"}</Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </div>
        <div>
          <Title order={3} size="h6" mb="xs">
            Installed packages
          </Title>
          <Table withTableBorder striped>
            <Table.Tbody>
              {doc.plugins.map((p) => (
                <Table.Tr key={p.name}>
                  <Table.Td>
                    <Text size="sm">{p.name}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm" c="dimmed">
                      {p.version} · API {p.api_version}
                    </Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          {Object.keys(doc.templates).length > 0 && (
            <>
              <Title order={3} size="h6" my="xs">
                Plugin templates
              </Title>
              <Stack gap="xs">
                {Object.entries(doc.templates).map(([name, t]) => (
                  <Snippet key={name} text={stringify({ templates: { [name]: t } }).trimEnd()} />
                ))}
              </Stack>
            </>
          )}
        </div>
      </SimpleGrid>
      <Drawer opened={!!open} onClose={() => setOpen(null)} position="right" size={560} title={<Text fw={600}>{open?.kind === "sink" ? "Sink" : "Parser"}</Text>}>
        {open && <ExtensionDetail ext={open} />}
      </Drawer>
    </Stack>
  );
}
