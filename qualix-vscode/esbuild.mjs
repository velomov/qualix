import { readdirSync } from "node:fs";
import * as esbuild from "esbuild";

const production = process.argv.includes("--production");
const watch = process.argv.includes("--watch");
const tests = process.argv.includes("--tests");

const common = {
  bundle: true,
  format: "cjs",
  platform: "node",
  target: "node18",
  external: ["vscode"],
  logLevel: "info",
};

// Unit tests cover the modules that do not import 'vscode'; they run with 'node --test'.
const options = tests
  ? {
      ...common,
      entryPoints: readdirSync("test")
        .filter((name) => name.endsWith(".test.ts"))
        .map((name) => `test/${name}`),
      outdir: "dist-test",
      sourcemap: "inline",
      logLevel: "warning",
    }
  : {
      ...common,
      entryPoints: ["src/extension.ts"],
      outfile: "dist/extension.js",
      sourcemap: !production,
      minify: production,
    };

const context = await esbuild.context(options);
if (watch) {
  await context.watch();
} else {
  await context.rebuild();
  await context.dispose();
}
