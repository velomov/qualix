# qualix-web frontend

React + TypeScript + Vite single-page app of qualix-web. It talks to the backend only through
the HTTP API described in [`../API.md`](../API.md) (same origin, under `/api`).

```sh
npm ci
QUALIX_WEB_URL=http://127.0.0.1:8080 npm run dev   # dev server, proxies /api /healthz /readyz /metrics
npm run build        # type check + production build into ../src/qualix_web/static
npm run test         # Vitest unit tests
npm run lint         # ESLint (flat config, typescript-eslint)
npm run typecheck
```

Everything is bundled locally (no CDN). Heavy parts are loaded on demand: the configuration
editor (CodeMirror), the plugin catalog, the full Tabler icon set (only for icons of third-party
plugins) and ELK, which runs in a web worker.

## Layout

| Path | |
|---|---|
| `src/api/` | typed client (`client.ts`), types mirroring API.md, TanStack Query hooks, SSE hook with reconnect |
| `src/status/` | task/run status → colour, icon and label; worst-of; formatting |
| `src/graph/` | pure graph model (`model.ts`: nodes, edges, collapse, closures, filters), ELK layout (`layout.ts`), React Flow view (`TaskGraph.tsx`) |
| `src/runs/` | SSE reducer of a run (`reducer.ts`), plan confirmation, run actions |
| `src/logs/` | log viewer (paged or streamed, ANSI colours, search, follow, download) |
| `src/forms/` | JSON Schema → form generator (`model.ts`, `values.ts`, `SchemaForm.tsx`) |
| `src/config/` | raw editor, generated forms, locating nodes in YAML/JSON/TOML |
| `src/pages/` | Graph, Runs, Run detail, Configuration, Plugins |
