import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { execFileSync } from "node:child_process";

const appDir = resolve(import.meta.dirname, "..");
const rolldownBin = join(
  appDir,
  "node_modules",
  ".bin",
  process.platform === "win32" ? "rolldown.cmd" : "rolldown",
);
const testSrc = join(appDir, "tests", "settings.test.ts");
const outDir = mkdtempSync(join(tmpdir(), "deskai-app-tests-"));

try {
  writeFileSync(join(outDir, "package.json"), '{"type":"module"}\n');
  execFileSync(
    rolldownBin,
    [testSrc, "--platform", "node", "--format", "esm", "-d", outDir],
    { cwd: appDir, stdio: "inherit", shell: process.platform === "win32" },
  );
  execFileSync(
    process.execPath,
    ["--test", join(outDir, "settings.test.js")],
    { cwd: appDir, stdio: "inherit" },
  );
} finally {
  rmSync(outDir, { recursive: true, force: true });
}
