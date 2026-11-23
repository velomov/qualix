import { isRouteErrorResponse, useRouteError } from "react-router-dom";
import { Button, Center, Code, Stack, Text, Title } from "@mantine/core";

/** Shown instead of a page that failed to render. */
export function RouteError() {
  const error = useRouteError();
  const message = isRouteErrorResponse(error) ? `${error.status} ${error.statusText}` : error instanceof Error ? error.message : String(error);
  return (
    <Center p="xl">
      <Stack maw={640} gap="sm" role="alert">
        <Title order={2} size="h4">
          This page failed
        </Title>
        <Text size="sm">An unexpected error occurred while showing this page.</Text>
        <Code block>{message}</Code>
        <Button w="fit-content" onClick={() => window.location.reload()}>
          Reload
        </Button>
      </Stack>
    </Center>
  );
}
