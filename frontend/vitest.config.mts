import { realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// realpathSync.native returns the drive letter in its real case. Without it, a shell whose cwd
// is "c:\..." (VS Code) and Vitest's "C:/..." load two copies of vitest on Windows.
const root = realpathSync.native(fileURLToPath(new URL(".", import.meta.url)));

export default defineConfig({
  root,
  resolve: {
    alias: { "@": `${root}/src` },
  },
  test: {
    environment: "node",
    include: ["tests/unit/**/*.test.ts"],
  },
});
