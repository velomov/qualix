import { lazy, Suspense, type ReactNode } from "react";
import { createBrowserRouter, Navigate, RouterProvider } from "react-router-dom";
import { Center, Loader } from "@mantine/core";
import { AuthGate } from "./shell/AuthGate";
import { Shell } from "./shell/Shell";
import { GraphPage } from "./pages/GraphPage";
import { RunsPage } from "./pages/RunsPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { RouteError } from "./pages/RouteError";

const ConfigPage = lazy(() => import("./pages/config/ConfigPage"));
const PluginsPage = lazy(() => import("./pages/PluginsPage"));

function Lazy({ children }: { children: ReactNode }) {
  return (
    <Suspense
      fallback={
        <Center h={200}>
          <Loader size="sm" aria-label="Loading" />
        </Center>
      }
    >
      {children}
    </Suspense>
  );
}

const pages = [
  { index: true, element: <Navigate to="/graph" replace /> },
  { path: "graph", element: <GraphPage /> },
  { path: "runs", element: <RunsPage /> },
  { path: "runs/:runId", element: <RunDetailPage /> },
  {
    path: "config",
    element: (
      <Lazy>
        <ConfigPage />
      </Lazy>
    ),
  },
  {
    path: "plugins",
    element: (
      <Lazy>
        <PluginsPage />
      </Lazy>
    ),
  },
  { path: "*", element: <NotFoundPage /> },
];

const router = createBrowserRouter([
  {
    path: "/",
    element: (
      <AuthGate>
        <Shell />
      </AuthGate>
    ),
    errorElement: <RouteError />,
    // a failing page keeps the shell (navigation) usable
    children: [{ errorElement: <RouteError />, children: pages }],
  },
]);

export function App() {
  return <RouterProvider router={router} />;
}
