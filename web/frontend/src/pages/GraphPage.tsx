import { useCallback, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button, Drawer, Group, MultiSelect, Switch, Text, Tooltip } from "@mantine/core";
import { IconPlayerPlay } from "@tabler/icons-react";
import { useGraph, useProject, useSession } from "../api/queries";
import { TaskGraph } from "../graph/TaskGraph";
import { adjacency, fromGraphDocument, notGreenUpstream } from "../graph/model";
import { TaskPanel, type TaskAction } from "../tasks/TaskPanel";
import { useRunLauncher } from "../runs/RunLauncher";
import { runRequest } from "../runs/request";
import { usePermissions, RUN_DENIED } from "../shell/permissions";
import { useParserIcons } from "../components/useParserIcons";
import { Empty, ErrorState, Loading } from "../components/states";

const DRAWER_WIDTH = 600;

export function GraphPage() {
  const project = useProject();
  const [profiles, setProfiles] = useState<string[]>([]);
  const [reuse, setReuse] = useState(true);
  const graph = useGraph(profiles);
  const session = useSession();
  const perms = usePermissions();
  const parserIcon = useParserIcons();
  const { launch, element: launcher } = useRunLauncher();
  const [params, setParams] = useSearchParams();
  const selected = params.get("task");

  const select = useCallback(
    (id: string | null) =>
      setParams(
        (p) => {
          const next = new URLSearchParams(p);
          if (id) next.set("task", id);
          else next.delete("task");
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );

  const input = useMemo(() => (graph.data ? fromGraphDocument(graph.data) : null), [graph.data]);
  const adj = useMemo(() => (input ? adjacency(input) : null), [input]);
  const states = useMemo(() => session.data?.tasks ?? {}, [session.data]);
  const taskDoc = useMemo(() => graph.data?.tasks.find((t) => t.id === selected), [graph.data, selected]);

  const runTask = (id: string, action: TaskAction) => {
    const request = runRequest({
      selectors: [id],
      mode: action === "parse_only" ? "only" : action,
      parse_only: action === "parse_only",
      reuse,
      profiles,
    });
    const notGreen = action === "only" && adj ? notGreenUpstream(adj, [id], states) : [];
    const titles: Record<TaskAction, string> = {
      deps: `Run ${id}`,
      only: `Run only ${id}`,
      downstream: `Run ${id} and its downstream`,
      parse_only: `Parse the reports of ${id}`,
    };
    launch({
      request,
      title: titles[action],
      warning: notGreen.length ? (
        <Text size="sm">
          {notGreen.length} upstream task{notGreen.length === 1 ? " is" : "s are"} not green in the session:{" "}
          <b>{notGreen.slice(0, 6).join(", ")}</b>
          {notGreen.length > 6 ? "…" : ""}. Their outputs may be missing or stale.
        </Text>
      ) : undefined,
    });
  };

  const profileOptions = project.data?.profiles ?? [];
  const runAll = (
    <Button
      size="xs"
      leftSection={<IconPlayerPlay size={14} />}
      disabled={!perms.run}
      onClick={() => launch({ request: runRequest({ reuse, profiles }), title: "Run all tasks" })}
    >
      Run all
    </Button>
  );
  const toolbar = (
    <>
      {profileOptions.length > 0 && (
        <MultiSelect
          size="xs"
          w={180}
          data={profileOptions}
          value={profiles}
          onChange={setProfiles}
          placeholder="Profiles"
          aria-label="Profiles"
          clearable
        />
      )}
      <Tooltip label="Skip dependencies unchanged since an earlier success">
        <div>
          <Switch size="xs" label="Reuse unchanged deps" checked={reuse} onChange={(e) => setReuse(e.currentTarget.checked)} />
        </div>
      </Tooltip>
      {perms.run ? runAll : <Tooltip label={RUN_DENIED}>{runAll}</Tooltip>}
    </>
  );

  let body;
  if (graph.isPending) body = <Loading label="Loading the task graph…" />;
  else if (graph.isError) body = <ErrorState error={graph.error} title="Cannot load the task graph" retry={() => void graph.refetch()} />;
  else if (!input || input.tasks.length === 0) body = <Empty title="No tasks">The configuration defines no task.</Empty>;
  else
    body = (
      <TaskGraph
        input={input}
        states={states}
        selected={selected}
        onSelect={select}
        parserIcon={parserIcon}
        toolbar={toolbar}
        label="Task graph of the project"
      />
    );

  return (
    <Group gap={0} style={{ flex: 1, minHeight: 0 }} align="stretch" wrap="nowrap">
      <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", marginRight: selected ? DRAWER_WIDTH : 0 }}>
        {session.isError && (
          <Text size="xs" c="red" mb={4}>
            Task states unavailable: {String(session.error)}
          </Text>
        )}
        {body}
      </div>
      {launcher}
      <Drawer
        opened={!!selected}
        onClose={() => select(null)}
        position="right"
        size={DRAWER_WIDTH}
        withOverlay={false}
        lockScroll={false}
        trapFocus={false}
        closeOnClickOutside={false}
        title={<Text fw={600}>Task</Text>}
        shadow="xl"
        styles={{ body: { height: "calc(100% - 60px)" } }}
      >
        {selected && (
          <TaskPanel
            key={selected}
            taskId={selected}
            task={taskDoc}
            state={states[selected]}
            onSelect={select}
            canRun={perms.run}
            onRun={(a) => runTask(selected, a)}
            parserIcon={parserIcon}
          />
        )}
      </Drawer>
    </Group>
  );
}
