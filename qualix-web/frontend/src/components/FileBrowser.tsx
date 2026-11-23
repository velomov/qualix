import { useCallback, useState, type ReactNode } from "react";
import { Anchor, Breadcrumbs, Button, Group, Modal, ScrollArea, Stack, Table, Text, UnstyledButton } from "@mantine/core";
import { IconFile, IconFolder, IconFolderUp } from "@tabler/icons-react";
import { useFiles } from "../api/queries";
import { Empty, ErrorState, Loading } from "./states";

interface BrowserState {
  pick: (path: string) => void;
  directories: boolean;
}

function join(dir: string, name: string) {
  return dir ? `${dir}/${name}` : name;
}

function FileBrowserModal({ state, onClose }: { state: BrowserState; onClose: () => void }) {
  const [dir, setDir] = useState("");
  const files = useFiles(dir);
  const parts = dir ? dir.split("/") : [];
  const choose = (path: string) => {
    state.pick(path);
    onClose();
  };
  return (
    <Modal opened onClose={onClose} title="Workspace files" size="lg">
      <Stack gap="xs">
        <Breadcrumbs separator="/">
          <Anchor component="button" type="button" size="sm" onClick={() => setDir("")}>
            (config dir)
          </Anchor>
          {parts.map((p, i) => (
            <Anchor key={i} component="button" type="button" size="sm" onClick={() => setDir(parts.slice(0, i + 1).join("/"))}>
              {p}
            </Anchor>
          ))}
        </Breadcrumbs>
        {files.isPending && <Loading h={120} />}
        {files.isError && <ErrorState error={files.error} retry={() => void files.refetch()} />}
        {files.data && (
          <ScrollArea.Autosize mah={380}>
            <Table highlightOnHover aria-label={`Contents of ${dir || "the configuration directory"}`}>
              <Table.Tbody>
                {dir && (
                  <Table.Tr>
                    <Table.Td colSpan={2}>
                      <UnstyledButton onClick={() => setDir(parts.slice(0, -1).join("/"))}>
                        <Group gap={6}>
                          <IconFolderUp size={16} />
                          <Text size="sm">..</Text>
                        </Group>
                      </UnstyledButton>
                    </Table.Td>
                  </Table.Tr>
                )}
                {files.data.entries.map((e) => (
                  <Table.Tr key={e.name}>
                    <Table.Td>
                      <UnstyledButton
                        onClick={() => (e.type === "dir" ? setDir(join(dir, e.name)) : choose(join(dir, e.name)))}
                        aria-label={e.type === "dir" ? `Open folder ${e.name}` : `Choose file ${e.name}`}
                      >
                        <Group gap={6} wrap="nowrap">
                          {e.type === "dir" ? <IconFolder size={16} /> : <IconFile size={16} />}
                          <Text size="sm" ff="monospace">
                            {e.name}
                          </Text>
                        </Group>
                      </UnstyledButton>
                    </Table.Td>
                    <Table.Td w={130} ta="right">
                      {e.type === "dir" && state.directories ? (
                        <Button size="compact-xs" variant="light" onClick={() => choose(join(dir, e.name))}>
                          Choose folder
                        </Button>
                      ) : e.size !== undefined ? (
                        <Text size="xs" c="dimmed">
                          {e.size < 1024 ? `${e.size} B` : `${Math.round(e.size / 1024)} KiB`}
                        </Text>
                      ) : null}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            {files.data.entries.length === 0 && <Empty title="Empty folder" />}
          </ScrollArea.Autosize>
        )}
        {state.directories && (
          <Group justify="flex-end">
            <Button size="xs" variant="light" onClick={() => choose(dir || ".")}>
              Choose this folder
            </Button>
          </Group>
        )}
      </Stack>
    </Modal>
  );
}

/** `browse(pick, {directories})` opens the workspace file browser (`GET /files`). */
export function useFileBrowser(): { browse: (pick: (path: string) => void, opts: { directories: boolean }) => void; element: ReactNode } {
  const [state, setState] = useState<BrowserState | null>(null);
  const browse = useCallback((pick: (path: string) => void, opts: { directories: boolean }) => setState({ pick, directories: opts.directories }), []);
  return { browse, element: state ? <FileBrowserModal state={state} onClose={() => setState(null)} /> : null };
}
