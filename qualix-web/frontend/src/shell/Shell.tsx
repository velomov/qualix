import { Link, NavLink as RouterNavLink, Outlet, useLocation } from "react-router-dom";
import {
  ActionIcon,
  Anchor,
  AppShell,
  Badge,
  Group,
  Menu,
  NavLink,
  Stack,
  Text,
  Tooltip,
  UnstyledButton,
  useComputedColorScheme,
  useMantineColorScheme,
} from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import {
  IconAlertTriangle,
  IconChevronDown,
  IconCircleCheck,
  IconHierarchy3,
  IconInfoCircle,
  IconListDetails,
  IconLogout,
  IconMoon,
  IconPlugConnected,
  IconPuzzle,
  IconSettings,
  IconSun,
  IconUser,
  IconWifi,
  IconWifiOff,
} from "@tabler/icons-react";
import { api } from "../api/client";
import { keys, useCheck, useMe, useProject, useSession } from "../api/queries";
import { useGlobalEvents } from "./useGlobalEvents";
import type { StreamStatus } from "../api/sse";

const NAV = [
  { to: "/graph", label: "Graph", icon: IconHierarchy3 },
  { to: "/runs", label: "Runs", icon: IconListDetails },
  { to: "/config", label: "Configuration", icon: IconSettings },
  { to: "/plugins", label: "Plugins", icon: IconPuzzle },
];

function ThemeToggle() {
  const { setColorScheme } = useMantineColorScheme();
  const computed = useComputedColorScheme("light", { getInitialValueInEffect: true });
  const next = computed === "dark" ? "light" : "dark";
  return (
    <Tooltip label={`Switch to ${next} theme`}>
      <ActionIcon variant="default" size="md" aria-label={`Switch to ${next} theme`} onClick={() => setColorScheme(next)}>
        {computed === "dark" ? <IconSun size={16} /> : <IconMoon size={16} />}
      </ActionIcon>
    </Tooltip>
  );
}

function CheckBadge() {
  const check = useCheck();
  if (check.isPending) return null;
  if (check.isError) {
    return (
      <Badge color="gray" variant="light" leftSection={<IconAlertTriangle size={12} />}>
        Check unavailable
      </Badge>
    );
  }
  const errors = check.data.errors.length;
  const valid = check.data.valid && check.data.kind !== "error";
  return (
    <Tooltip label={valid ? `${check.data.warnings.length} warning(s)` : "Open the configuration to see the errors"}>
      <Badge
        component={Link}
        to="/config"
        color={valid ? "green" : "red"}
        variant="light"
        leftSection={valid ? <IconCircleCheck size={12} /> : <IconAlertTriangle size={12} />}
        style={{ cursor: "pointer" }}
        aria-label={valid ? "Configuration valid" : `Configuration has ${errors || "loading"} errors`}
      >
        {valid ? "Config valid" : check.data.kind === "error" ? "Config cannot be loaded" : `${errors} error${errors === 1 ? "" : "s"}`}
      </Badge>
    </Tooltip>
  );
}

function LiveIndicator({ status }: { status: StreamStatus }) {
  const live = status === "open";
  const label = live ? "Live" : status === "connecting" ? "Connecting…" : status === "idle" ? "Offline" : "Reconnecting…";
  return (
    <Tooltip label={live ? "Receiving live updates" : "Live updates interrupted; reconnecting"}>
      <Badge
        variant="dot"
        color={live ? "green" : "orange"}
        leftSection={live ? <IconWifi size={12} /> : <IconWifiOff size={12} />}
        aria-live="polite"
      >
        {label}
      </Badge>
    </Tooltip>
  );
}

function ActiveRuns() {
  const session = useSession();
  const n = session.data?.active_runs.length ?? 0;
  if (!n) return null;
  return (
    <Badge component={Link} to="/runs" color="yellow" variant="light" leftSection={<IconPlugConnected size={12} />} style={{ cursor: "pointer" }}>
      {n} active run{n === 1 ? "" : "s"}
    </Badge>
  );
}

function UserMenu() {
  const me = useMe();
  const client = useQueryClient();
  if (!me.data) return null;
  const { user, role, auth } = me.data;
  const logout = async () => {
    try {
      await api.logout();
    } finally {
      client.clear();
      await client.invalidateQueries({ queryKey: keys.me });
    }
  };
  return (
    <Menu position="bottom-end" withArrow>
      <Menu.Target>
        <UnstyledButton aria-label={`User ${user}, role ${role}`}>
          <Group gap={6} wrap="nowrap">
            <IconUser size={16} />
            <Text size="sm" fw={500}>
              {user}
            </Text>
            <Badge size="xs" variant="outline" color={role === "admin" ? "grape" : role === "operator" ? "blue" : "gray"}>
              {role}
            </Badge>
            <IconChevronDown size={14} />
          </Group>
        </UnstyledButton>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Label>
          Signed in as {user} ({role})
        </Menu.Label>
        <Menu.Label>Authentication: {auth}</Menu.Label>
        {auth === "local" && (
          <Menu.Item leftSection={<IconLogout size={14} />} onClick={() => void logout()}>
            Sign out
          </Menu.Item>
        )}
      </Menu.Dropdown>
    </Menu>
  );
}

export function Shell() {
  const project = useProject();
  const stream = useGlobalEvents();
  const location = useLocation();
  const versions = project.data?.versions;

  return (
    <AppShell header={{ height: 52 }} navbar={{ width: 188, breakpoint: 0 }} padding="sm">
      <Anchor
        href="#main"
        style={{ position: "absolute", left: -9999, top: 0, zIndex: 1000 }}
        onFocus={(e) => (e.currentTarget.style.left = "8px")}
        onBlur={(e) => (e.currentTarget.style.left = "-9999px")}
      >
        Skip to content
      </Anchor>
      <AppShell.Header px="sm">
        <Group h="100%" justify="space-between" wrap="nowrap">
          <Group gap="sm" wrap="nowrap">
            <img src="/favicon.svg" alt="" width={24} height={24} />
            <Text fw={700} size="lg" component="h1" m={0}>
              {project.data?.project ?? "Qualix"}
            </Text>
            {versions && (
              <Tooltip
                multiline
                label={
                  <Stack gap={0}>
                    {Object.entries(versions).map(([k, v]) => (
                      <Text key={k} size="xs">
                        {k}: {String(v)}
                      </Text>
                    ))}
                  </Stack>
                }
              >
                <ActionIcon variant="subtle" color="gray" size="sm" aria-label="Versions">
                  <IconInfoCircle size={16} />
                </ActionIcon>
              </Tooltip>
            )}
            <CheckBadge />
            <ActiveRuns />
          </Group>
          <Group gap="sm" wrap="nowrap">
            <LiveIndicator status={stream} />
            <ThemeToggle />
            <UserMenu />
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Navbar p="xs" aria-label="Main navigation">
        {NAV.map((item) => (
          <NavLink
            key={item.to}
            component={RouterNavLink}
            to={item.to}
            label={item.label}
            leftSection={<item.icon size={18} />}
            active={location.pathname === item.to || location.pathname.startsWith(`${item.to}/`)}
            style={{ borderRadius: 4 }}
          />
        ))}
      </AppShell.Navbar>
      <AppShell.Main id="main" style={{ display: "flex", flexDirection: "column", height: "100dvh" }}>
        <Outlet />
      </AppShell.Main>
    </AppShell>
  );
}
