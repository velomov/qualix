import { useCallback, useMemo } from "react";
import { usePlugins } from "../api/queries";

/** parser name → Tabler icon name (from `/plugins`) */
export function useParserIcons(): (parser: string) => string | undefined {
  const plugins = usePlugins();
  const map = useMemo(() => new Map((plugins.data?.parsers ?? []).map((p) => [p.name, p.icon])), [plugins.data]);
  return useCallback((parser: string) => map.get(parser), [map]);
}
