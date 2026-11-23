import { createTheme, type MantineColorsTuple } from "@mantine/core";

const steel: MantineColorsTuple = [
  "#eef3fa",
  "#dce4ef",
  "#b5c7df",
  "#8ba8cf",
  "#688dc1",
  "#527cb9",
  "#4574b6",
  "#3662a0",
  "#2d5790",
  "#1f4b80",
];

export const theme = createTheme({
  primaryColor: "steel",
  colors: { steel },
  defaultRadius: "sm",
  fontFamily:
    "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif",
  fontFamilyMonospace: "'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
  headings: { fontWeight: "650" },
  focusRing: "auto",
  cursorType: "pointer",
  components: {
    Button: { defaultProps: { size: "xs" } },
    Badge: { defaultProps: { radius: "sm" }, styles: { root: { textTransform: "none", letterSpacing: 0 } } },
    Tooltip: { defaultProps: { withArrow: true, openDelay: 250 } },
    Table: { defaultProps: { verticalSpacing: 6, horizontalSpacing: "sm", fz: "sm" } },
  },
});
