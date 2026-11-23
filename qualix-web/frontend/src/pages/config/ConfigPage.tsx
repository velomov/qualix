import { useCallback, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Stack, Tabs, Title, Group } from "@mantine/core";
import { IconCode, IconForms } from "@tabler/icons-react";
import { RawEditor } from "../../config/RawEditor";
import { FormsEditor } from "../../config/FormsEditor";
import { useDirtyGuard } from "../../config/useDirtyGuard";
import { usePermissions } from "../../shell/permissions";

export default function ConfigPage() {
  const perms = usePermissions();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "forms" ? "forms" : "editor";
  const [dirty, setDirtyState] = useState(false);
  const setDirty = useCallback((d: boolean) => setDirtyState(d), []);
  const guard = useDirtyGuard(dirty);

  const switchTab = (t: string | null) => {
    if (!t || t === tab) return;
    if (dirty && !window.confirm("Discard your unsaved changes?")) return;
    setDirtyState(false);
    setParams((p) => {
      const n = new URLSearchParams(p);
      n.set("tab", t);
      return n;
    });
  };

  return (
    <Stack gap="sm" style={{ flex: 1, minHeight: 0 }}>
      <Group justify="space-between">
        <Title order={2} size="h4">
          Configuration
        </Title>
      </Group>
      <Tabs value={tab} onChange={switchTab} keepMounted={false} style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
        <Tabs.List>
          <Tabs.Tab value="editor" leftSection={<IconCode size={14} />}>
            Raw editor
          </Tabs.Tab>
          <Tabs.Tab value="forms" leftSection={<IconForms size={14} />}>
            Forms
          </Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="editor" pt="sm" style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
          <RawEditor canEdit={perms.edit} onDirty={setDirty} />
        </Tabs.Panel>
        <Tabs.Panel value="forms" pt="sm" style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
          <FormsEditor canEdit={perms.edit} onDirty={setDirty} />
        </Tabs.Panel>
      </Tabs>
      {guard}
    </Stack>
  );
}
