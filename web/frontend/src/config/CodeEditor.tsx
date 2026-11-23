import { useMemo } from "react";
import CodeMirror, { EditorView, type Extension } from "@uiw/react-codemirror";
import { StreamLanguage } from "@codemirror/language";
import { toml } from "@codemirror/legacy-modes/mode/toml";
import { json } from "@codemirror/lang-json";
import { yaml } from "@codemirror/lang-yaml";
import { jsonSchema } from "codemirror-json-schema";
import { yamlSchema } from "codemirror-json-schema/yaml";
import { unifiedMergeView } from "@codemirror/merge";
import { useComputedColorScheme } from "@mantine/core";
import type { ConfigFormat, JsonSchema } from "../api/types";

type CmSchema = Parameters<typeof yamlSchema>[0];

export interface CodeEditorProps {
  value: string;
  format: ConfigFormat;
  onChange?: (value: string) => void;
  readOnly?: boolean;
  /** JSON Schema of the configuration (validation, completion, hover) for YAML and JSON */
  schema?: JsonSchema | null;
  /** show a diff against this text */
  original?: string;
  height?: string;
  onView?: (view: EditorView) => void;
  label?: string;
}

export function languageExtensions(format: ConfigFormat, schema?: JsonSchema | null): Extension[] {
  const s = schema ? (schema as unknown as CmSchema) : null;
  if (format === "toml") return [StreamLanguage.define(toml)];
  if (format === "json") return s ? [jsonSchema(s)] : [json()];
  return s ? [yamlSchema(s)] : [yaml()];
}

export function CodeEditor({ value, format, onChange, readOnly = false, schema, original, height = "100%", onView, label = "Configuration file" }: CodeEditorProps) {
  const scheme = useComputedColorScheme("light");
  const extensions = useMemo(() => {
    const ext: Extension[] = [
      ...languageExtensions(format, original === undefined ? schema : null),
      EditorView.lineWrapping,
      EditorView.contentAttributes.of({ "aria-label": label }),
    ];
    if (original !== undefined) ext.push(unifiedMergeView({ original, mergeControls: false, highlightChanges: true }));
    return ext;
  }, [format, schema, original, label]);
  return (
    <CodeMirror
      value={value}
      height={height}
      theme={scheme === "dark" ? "dark" : "light"}
      extensions={extensions}
      editable={!readOnly}
      readOnly={readOnly}
      onChange={onChange}
      onCreateEditor={(view) => onView?.(view)}
      basicSetup={{ highlightActiveLine: !readOnly }}
      style={{ height, border: "1px solid var(--mantine-color-default-border)", borderRadius: 4, overflow: "hidden" }}
    />
  );
}
