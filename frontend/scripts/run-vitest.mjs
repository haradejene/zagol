#!/usr/bin/env node
// Windows: a shell whose cwd is "c:\..." (lower-case drive, e.g. VS Code) makes Node load two copies
// of vitest ("Cannot read properties of undefined (reading 'config')"). Re-run vitest from the real,
// correctly cased path so every module resolves to one copy.
import { realpathSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { join } from "node:path";

const cwd = realpathSync.native(process.cwd());
const cli = join(cwd, "node_modules", "vitest", "vitest.mjs");
const run = spawnSync(process.execPath, [cli, ...process.argv.slice(2)], { cwd, stdio: "inherit" });
process.exit(run.status ?? 1);
