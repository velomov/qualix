import { useEffect, useState } from "react";
import {
  IconBug,
  IconChartDots,
  IconChartPie,
  IconDatabase,
  IconFileText,
  IconHammer,
  IconHierarchy,
  IconListCheck,
  IconPuzzle,
  IconTestPipe,
  type Icon,
  type IconProps,
} from "@tabler/icons-react";

/** Icons of the standard plugins, available without loading the whole icon set. */
const STATIC: Record<string, Icon> = {
  bug: IconBug,
  "chart-dots": IconChartDots,
  "chart-pie": IconChartPie,
  database: IconDatabase,
  "file-text": IconFileText,
  hammer: IconHammer,
  hierarchy: IconHierarchy,
  "list-check": IconListCheck,
  puzzle: IconPuzzle,
  "test-pipe": IconTestPipe,
};

/** `test-pipe` → `IconTestPipe` */
export function tablerComponentName(kebab: string): string {
  return (
    "Icon" +
    kebab
      .trim()
      .split(/[-_\s]+/)
      .filter(Boolean)
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join("")
  );
}

let allIcons: Promise<Record<string, Icon>> | null = null;
const resolved = new Map<string, Icon | null>();

function loadAll(): Promise<Record<string, Icon>> {
  if (!allIcons) {
    allIcons = import("@tabler/icons-react/icons/index").then((m) => m as unknown as Record<string, Icon>);
  }
  return allIcons;
}

export function PluginIcon({ name, fallback = IconPuzzle, ...props }: { name: string | null | undefined; fallback?: Icon } & IconProps) {
  const key = (name ?? "").trim();
  const known = STATIC[key] ?? resolved.get(key) ?? null;
  const [loaded, setLoaded] = useState<{ key: string; icon: Icon | null } | null>(null);

  useEffect(() => {
    if (!key || STATIC[key] || resolved.has(key)) return;
    let alive = true;
    loadAll()
      .then((icons) => {
        const icon = icons[tablerComponentName(key)] ?? null;
        resolved.set(key, icon);
        if (alive) setLoaded({ key, icon });
      })
      .catch(() => resolved.set(key, null));
    return () => {
      alive = false;
    };
  }, [key]);

  const Cmp = known ?? (loaded?.key === key ? loaded.icon : null) ?? fallback;
  return <Cmp size={18} stroke={1.7} aria-hidden {...props} />;
}
