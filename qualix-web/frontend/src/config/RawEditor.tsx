import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Anchor, Badge, Button, Group, Modal, Paper, ScrollArea, Select, Stack, Text, TextInput, Title, Tooltip } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useQueryClient } from "@tanstack/react-query";
import type { EditorView } from "@uiw/react-codemirror";
import { IconAlertTriangle, IconCheck, IconDeviceFloppy, IconLock, IconRefresh } from "@tabler/icons-react";
import { api, errorMessage, isApiError } from "../api/client";
import { keys, useConfigFile, useGraph, useSchema } from "../api/queries";
import type { CheckDocument, CheckIssue, ConfigDocument } from "../api/types";
import { beginOwnSave, rememberOwnEtag } from "../api/ownChanges";
import { CONFIG_CHANGED_EVENT } from "../shell/useGlobalEvents";
import { CodeEditor } from "./CodeEditor";
import { IssueList } from "./IssueList";
import { findOffset, locationPath } from "./locate";
import { sanitizeSchema } from "./schema";
import { Loading, ErrorState } from "../components/states";
import { EDIT_DENIED } from "../shell/permissions";

interface Props {
  canEdit: boolean;
  onDirty: (dirty: boolean) => void;
}

function baseName(path: string) {
  return path.split("/").pop() ?? path;
}

export function RawEditor({ canEdit, onDirty }: Props) {
  const [file, setFile] = useState<string | undefined>(undefined);
  const config = useConfigFile(file);
  return config.isPending ? (
    <Loading label="Loading the configuration…" />
  ) : config.isError ? (
    <ErrorState error={config.error} title="Cannot load the configuration" retry={() => void config.refetch()} />
  ) : (
    <EditorBody key={config.data.file} doc={config.data} canEdit={canEdit} onDirty={onDirty} onFile={setFile} />
  );
}

function EditorBody({ doc, canEdit, onDirty, onFile }: Props & { doc: ConfigDocument; onFile: (f: string) => void }) {
  const client = useQueryClient();
  const schema = useSchema();
  const graph = useGraph([]);
  const editorSchema = useMemo(() => (schema.data ? sanitizeSchema(schema.data).schema : null), [schema.data]);
  const [base, setBase] = useState({ content: doc.content, etag: doc.etag });
  const [content, setContent] = useState(doc.content);
  const [message, setMessage] = useState("");
  const [check, setCheck] = useState<CheckDocument | null>(null);
  const [busy, setBusy] = useState<"validate" | "save" | null>(null);
  const [conflict, setConflict] = useState<ConfigDocument | null>(null);
  const [external, setExternal] = useState(false);
  const [focusTask, setFocusTask] = useState<string | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const dirty = content !== base.content;
  const readOnly = !canEdit || !doc.writable;

  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);

  // the file changed on the server (another user, a terminal)
  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent<{ etag?: string; file?: string }>).detail;
      if (detail?.etag && detail.etag === base.etag) return;
      if (detail?.file && detail.file !== doc.file) return;
      if (dirty) setExternal(true);
      else void reload();
    };
    window.addEventListener(CONFIG_CHANGED_EVENT, handler);
    return () => window.removeEventListener(CONFIG_CHANGED_EVENT, handler);
  });

  const reload = async () => {
    const fresh = await api.config(doc.file);
    void client.invalidateQueries({ queryKey: keys.configAll });
    setBase({ content: fresh.content, etag: fresh.etag });
    setContent(fresh.content);
    setExternal(false);
    setConflict(null);
  };

  const taskIds = new Set(graph.data?.tasks.map((t) => t.id) ?? []);

  const jump = (issue: CheckIssue) => {
    const path = locationPath(issue.location, issue.field, taskIds);
    if (issue.location && taskIds.has(issue.location)) setFocusTask(issue.location);
    const view = viewRef.current;
    if (!path || !view) return;
    const offset = findOffset(view.state.doc.toString(), doc.format, path);
    if (offset === null) {
      notifications.show({ color: "gray", message: `${issue.location} is not defined in this file` });
      return;
    }
    const line = view.state.doc.lineAt(Math.min(offset, view.state.doc.length));
    view.dispatch({ selection: { anchor: line.from, head: line.to }, scrollIntoView: true });
    view.focus();
  };

  const validate = async () => {
    setBusy("validate");
    try {
      setCheck(await api.validateConfig(content, doc.file));
    } catch (e) {
      notifications.show({ color: "red", title: "Validation failed", message: errorMessage(e) });
    } finally {
      setBusy(null);
    }
  };

  const save = async (etag = base.etag) => {
    setBusy("save");
    const done = beginOwnSave();
    try {
      const result = await api.saveConfig({ file: doc.file, content, etag, message: message || undefined });
      rememberOwnEtag(result.etag);
      setBase({ content, etag: result.etag });
      setCheck(result.check);
      setMessage("");
      setConflict(null);
      setExternal(false);
      void client.invalidateQueries({ queryKey: keys.configAll });
      void client.invalidateQueries({ queryKey: keys.graphAll });
      void client.invalidateQueries({ queryKey: keys.check });
      void client.invalidateQueries({ queryKey: keys.project });
      notifications.show({ color: "green", title: "Saved", message: baseName(doc.file), icon: <IconCheck size={16} /> });
    } catch (e) {
      if (isApiError(e, 409)) {
        try {
          setConflict(await api.config(doc.file));
        } catch (err) {
          notifications.show({ color: "red", title: "Conflict", message: errorMessage(err) });
        }
      } else if (isApiError(e, 422) && e.check) {
        setCheck(e.check);
        notifications.show({ color: "red", title: "Not saved: the configuration is invalid", message: e.message });
      } else {
        notifications.show({ color: "red", title: "Save failed", message: errorMessage(e) });
      }
    } finally {
      done();
      setBusy(null);
    }
  };

  const focusDoc = focusTask ? graph.data?.tasks.find((t) => t.id === focusTask) : undefined;

  return (
    <Stack gap="xs" style={{ flex: 1, minHeight: 0 }}>
      <Group justify="space-between" wrap="nowrap">
        <Group gap="xs" wrap="nowrap">
          <Select
            size="xs"
            w={320}
            aria-label="Configuration file"
            data={doc.files.map((f) => ({ value: f, label: f }))}
            value={doc.file}
            allowDeselect={false}
            onChange={(f) => f && f !== doc.file && (!dirty || window.confirm("Discard your unsaved changes?")) && onFile(f)}
          />
          <Badge variant="outline" color="gray">
            {doc.format}
          </Badge>
          {dirty && (
            <Badge color="orange" variant="light">
              unsaved changes
            </Badge>
          )}
          {readOnly && (
            <Tooltip label={!doc.writable ? "The server cannot write this file" : EDIT_DENIED}>
              <Badge color="gray" leftSection={<IconLock size={12} />}>
                read-only
              </Badge>
            </Tooltip>
          )}
        </Group>
        <Group gap="xs" wrap="nowrap">
          {canEdit && (
            <Button variant="default" onClick={() => void validate()} loading={busy === "validate"}>
              Validate
            </Button>
          )}
          {!readOnly && (
            <>
              <TextInput size="xs" w={220} placeholder="Change note (optional)" aria-label="Change note" value={message} onChange={(e) => setMessage(e.currentTarget.value)} />
              <Button variant="default" disabled={!dirty} onClick={() => setContent(base.content)}>
                Revert
              </Button>
              <Button leftSection={<IconDeviceFloppy size={14} />} disabled={!dirty} loading={busy === "save"} onClick={() => void save()}>
                Save
              </Button>
            </>
          )}
        </Group>
      </Group>
      {external && (
        <Alert color="orange" p="xs" icon={<IconAlertTriangle size={16} />}>
          <Group justify="space-between">
            <Text size="sm">This file was changed on the server while you were editing it.</Text>
            <Button size="compact-xs" variant="light" color="orange" leftSection={<IconRefresh size={12} />} onClick={() => void reload()}>
              Reload (discard mine)
            </Button>
          </Group>
        </Alert>
      )}
      <Group align="stretch" gap="sm" wrap="nowrap" style={{ flex: 1, minHeight: 0 }}>
        <div style={{ flex: 1, minWidth: 0, minHeight: 300 }}>
          <CodeEditor
            value={content}
            format={doc.format}
            onChange={setContent}
            readOnly={readOnly}
            schema={editorSchema}
            onView={(v) => (viewRef.current = v)}
            height="100%"
            label={`Configuration file ${baseName(doc.file)}`}
          />
        </div>
        <Paper withBorder p="xs" w={340} style={{ display: "flex", flexDirection: "column" }}>
          <Title order={3} size="h6" mb={6}>
            Check
          </Title>
          <ScrollArea style={{ flex: 1 }}>
            {check ? (
              <IssueList check={check} onPick={jump} />
            ) : (
              <Text size="sm" c="dimmed">
                Press Validate to check your text with qualix (nothing is saved). The editor also checks the structure against the configuration schema as you type.
              </Text>
            )}
            {focusDoc && (
              <Paper withBorder p="xs" mt="sm">
                <Text size="sm" fw={600} ff="monospace">
                  {focusDoc.id}
                </Text>
                <Text size="xs" c="dimmed">
                  {Object.entries(focusDoc.sources)
                    .map(([k, v]) => `${k}: ${v}`)
                    .join(" · ") || "no provenance"}
                </Text>
                <Anchor component={Link} to={`/graph?task=${encodeURIComponent(focusDoc.id)}`} size="xs">
                  Show in the graph
                </Anchor>
              </Paper>
            )}
          </ScrollArea>
        </Paper>
      </Group>
      {conflict && (
        <Modal opened onClose={() => setConflict(null)} title="The file changed on the server" size="xl">
          <Stack gap="sm">
            <Text size="sm">
              Someone else saved {baseName(doc.file)} after you opened it. Differences between the server version and yours:
            </Text>
            <div style={{ height: 420 }}>
              <CodeEditor value={content} original={conflict.content} format={doc.format} readOnly height="420px" label="Your version compared with the server version" />
            </div>
            <Group justify="flex-end" gap="xs">
              <Button variant="default" onClick={() => setConflict(null)}>
                Keep editing
              </Button>
              <Button variant="light" color="orange" onClick={() => void reload()}>
                Discard mine, load theirs
              </Button>
              <Button color="red" onClick={() => void save(conflict.etag)} loading={busy === "save"}>
                Overwrite with mine
              </Button>
            </Group>
          </Stack>
        </Modal>
      )}
    </Stack>
  );
}
