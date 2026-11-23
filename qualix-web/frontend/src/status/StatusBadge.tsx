import { Badge, type BadgeProps } from "@mantine/core";
import {
  IconAlertOctagon,
  IconBan,
  IconCircleCheck,
  IconCircleDashed,
  IconCircleMinus,
  IconCircleX,
  IconClock,
  IconFlag,
  IconLoader2,
  IconPlayerSkipForward,
  type Icon,
  type IconProps,
} from "@tabler/icons-react";
import { statusInfo, type DisplayStatus } from "./status";
import classes from "./status.module.css";

const ICONS: Record<DisplayStatus, Icon> = {
  success: IconCircleCheck,
  gate_failed: IconFlag,
  failed: IconCircleX,
  error: IconAlertOctagon,
  running: IconLoader2,
  blocked: IconBan,
  queued: IconClock,
  skipped: IconPlayerSkipForward,
  cancelled: IconCircleMinus,
  never: IconCircleDashed,
};

export function StatusIcon({ status, ...props }: { status: DisplayStatus } & IconProps) {
  const Cmp = ICONS[status];
  const info = statusInfo(status);
  return (
    <Cmp
      size={16}
      stroke={2}
      color={`var(--mantine-color-${info.color}-${info.color === "gray" ? 6 : 7})`}
      className={status === "running" ? classes.spin : undefined}
      aria-hidden
      {...props}
    />
  );
}

export function StatusBadge({
  status,
  size = "sm",
  label,
  ...props
}: { status: DisplayStatus; label?: string } & Omit<BadgeProps, "color" | "leftSection">) {
  const info = statusInfo(status);
  return (
    <Badge
      size={size}
      color={info.color}
      variant={info.outline ? "outline" : "light"}
      leftSection={<StatusIcon status={status} size={13} />}
      className={classes.badge}
      {...props}
    >
      {label ?? info.label}
    </Badge>
  );
}
