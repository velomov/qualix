import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import type { PluginsDocument } from "../api/types";
import fixture from "./__fixtures__/plugins.json";
import { buildFormModel } from "./model";
import { SchemaForm } from "./SchemaForm";
import type { FormValues } from "./values";

const plugins = fixture as unknown as PluginsDocument;
const confluence = buildFormModel(plugins.sinks.find((s) => s.name === "confluence")?.options_schema ?? {});

function Harness({ initial = {}, onChange }: { initial?: FormValues; onChange?: (v: FormValues) => void }) {
  const [values, setValues] = useState<FormValues>(initial);
  return (
    <MantineProvider>
      <SchemaForm
        model={confluence}
        values={values}
        onChange={(v) => {
          setValues(v);
          onChange?.(v);
        }}
        options={(s) => (s === "components" ? ["core", "net"] : [])}
        secrets={new Set(["api_token"])}
      />
    </MantineProvider>
  );
}

describe("SchemaForm", () => {
  it("renders fieldsets in order, help text and an advanced section", () => {
    render(<Harness />);
    const legends = screen.getAllByText(/^(Connection|Pages|Behaviour)$/).map((e) => e.textContent);
    expect(legends.slice(0, 3)).toEqual(["Connection", "Pages", "Behaviour"]);
    expect(screen.getByText(/HTTPS Confluence base URL/)).toBeInTheDocument();
    expect(screen.getByText(/Advanced \(\d+\)/)).toBeInTheDocument();
  });

  it("edits values and shows the variable badge for ${...}", async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const user = userEvent.setup();
    const input = screen.getByRole("textbox", { name: "Space Key" });
    await user.type(input, "${{env:SPACE}");
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ space_key: "${env:SPACE}" }));
    expect(screen.getAllByText("variable").length).toBeGreaterThan(0);
  });

  it("never shows a secret and offers an environment reference", async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const secret = screen.getByPlaceholderText(/set — leave empty/);
    expect(secret).toHaveValue("");
    await userEvent.setup().click(screen.getByRole("button", { name: /Use \$\{env:API_TOKEN\}/ }));
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ api_token: "${env:API_TOKEN}" }));
  });

  it("is read-only when asked", () => {
    render(
      <MantineProvider>
        <SchemaForm model={confluence} values={{ space_key: "QA" }} onChange={() => undefined} readOnly />
      </MantineProvider>,
    );
    expect(screen.getByRole("textbox", { name: "Space Key" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Use \$\{env/ })).toBeNull();
  });
});
