import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Alert, Button, Center, Loader, Paper, PasswordInput, Stack, Text, TextInput, Title } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { IconAlertTriangle, IconLogin } from "@tabler/icons-react";
import { api, errorMessage, isApiError, onUnauthorized } from "../api/client";
import { keys, useMe } from "../api/queries";

export function AuthGate({ children }: { children: ReactNode }) {
  const me = useMe();
  const client = useQueryClient();

  useEffect(() => {
    onUnauthorized(() => void client.invalidateQueries({ queryKey: keys.me }));
    return () => onUnauthorized(null);
  }, [client]);

  if (me.isPending) {
    return (
      <Center h="100vh">
        <Loader aria-label="Loading" />
      </Center>
    );
  }
  if (me.isError) {
    if (isApiError(me.error, 401)) return <LoginPage />;
    return (
      <Center h="100vh" p="md">
        <Alert color="red" icon={<IconAlertTriangle />} title="Cannot reach the Qualix server" maw={520}>
          <Stack gap="xs">
            <Text size="sm">{errorMessage(me.error)}</Text>
            <Button size="xs" variant="light" color="red" onClick={() => void me.refetch()} w="fit-content">
              Retry
            </Button>
          </Stack>
        </Alert>
      </Center>
    );
  }
  return <>{children}</>;
}

export function LoginPage() {
  const client = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api.login(username, password);
      client.setQueryData(keys.me, me);
      await client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "me" });
    } catch (err) {
      setError(isApiError(err, 401) ? "Wrong user name or password." : errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Center h="100vh" p="md" component="main">
      <Paper withBorder p="xl" w={360} shadow="sm">
        <form onSubmit={(e) => void submit(e)} aria-labelledby="login-title">
          <Stack gap="md">
            <div>
              <Title order={2} id="login-title" size="h3">
                Qualix
              </Title>
              <Text size="sm" c="dimmed">
                Sign in to continue
              </Text>
            </div>
            {error && (
              <Alert color="red" icon={<IconAlertTriangle size={16} />} role="alert">
                {error}
              </Alert>
            )}
            <TextInput
              label="User name"
              autoComplete="username"
              required
              autoFocus
              value={username}
              onChange={(e) => setUsername(e.currentTarget.value)}
            />
            <PasswordInput
              label="Password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.currentTarget.value)}
            />
            <Button type="submit" size="sm" loading={busy} leftSection={<IconLogin size={16} />}>
              Sign in
            </Button>
          </Stack>
        </form>
      </Paper>
    </Center>
  );
}
