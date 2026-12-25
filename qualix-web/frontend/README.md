# qualix-web frontend

This is the single-page application of qualix-web. It uses React, TypeScript, and Vite. It
communicates with the backend only through the HTTP API (same origin, in `/api`). For the API, refer
to [`../API.md`](../API.md).

```sh
npm ci
QUALIX_WEB_URL=http://127.0.0.1:8080 npm run dev   # dev server, proxies /api /healthz /readyz /metrics
npm run build        # type check + production build into ../src/qualix_web/static
npm run test         # Vitest unit tests
npm run lint         # ESLint (flat config, typescript-eslint)
npm run typecheck
```

The build includes all the files, and the application does not use a CDN. It loads these large parts
only when they are necessary:

- the configuration editor (CodeMirror)
- the plugin catalog
- the full set of Tabler icons (only for the icons of other plugins)
- ELK, which runs in a web worker.

## Layout

| Path | Contents |
|---|---|
| `src/api/` | The typed client (`client.ts`), the types from API.md, the TanStack Query hooks, and the SSE hook, which connects again automatically. |
| `src/status/` | The color, icon, and label for each task and run status. The function that finds the worst status, and the text formats. |
| `src/graph/` | The graph model (`model.ts`: nodes, edges, collapse, closures, filters), the ELK layout (`layout.ts`), and the React Flow view (`TaskGraph.tsx`). |
| `src/runs/` | The SSE reducer of a run (`reducer.ts`), the confirmation of the plan, and the run actions. |
| `src/logs/` | The log viewer (pages or stream, ANSI colors, search, follow, download). |
| `src/forms/` | The generator that makes forms from a JSON Schema (`model.ts`, `values.ts`, `SchemaForm.tsx`). |
| `src/config/` | The text editor, the generated forms, and the function that finds nodes in YAML, JSON, and TOML. |
| `src/pages/` | The pages Graph, Runs, Run detail, Configuration, and Plugins. |
