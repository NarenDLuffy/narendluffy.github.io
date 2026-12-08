import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const checker = fileURLToPath(new URL("./check-meeting-health.mjs", import.meta.url));

function dataCopy(root, name, stamp) {
  const data = join(root, name, "public", "data");
  const meeting = join(data, "meetings", "ran-114");
  mkdirSync(meeting, { recursive: true });
  writeFileSync(join(data, "meetings.json"), JSON.stringify({ meetings: [
    { slug: "ran-114", name: "RAN#114", status: "active" },
  ] }));
  writeFileSync(join(meeting, "health.json"), JSON.stringify({
    schedule: { state: "ok", lastSuccessAt: stamp },
    drafts: { state: "ok", lastSuccessAt: stamp },
    warnings: [],
  }));
  return data;
}

test("a rerun checks fresh published data instead of its stale checkout", () => {
  const root = mkdtempSync(join(tmpdir(), "meeting-health-"));
  try {
    dataCopy(root, "old-checkout", new Date(Date.now() - 8 * 3.6e6).toISOString());
    const latest = dataCopy(root, "latest", new Date().toISOString());
    const options = { cwd: join(root, "old-checkout"), encoding: "utf8",
      env: { ...process.env, HEALTH_MAX_AGE_HOURS: "2", GITHUB_OUTPUT: "" } };
    const original = spawnSync(process.execPath, [checker], options);
    assert.equal(original.status, 1);
    assert.match(original.stderr, /schedule: last success 8 h ago/);
    const rerun = spawnSync(process.execPath, [checker, "--data-dir", latest], options);
    assert.equal(rerun.status, 0, rerun.stderr);
    assert.match(rerun.stdout, /healthy/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("latest published data still fails and requests recovery when genuinely stale", () => {
  const root = mkdtempSync(join(tmpdir(), "meeting-health-"));
  try {
    const latest = dataCopy(root, "latest", new Date(Date.now() - 8 * 3.6e6).toISOString());
    const output = join(root, "output");
    const result = spawnSync(process.execPath, [checker, "--data-dir", latest], {
      encoding: "utf8", env: { ...process.env, HEALTH_MAX_AGE_HOURS: "2", GITHUB_OUTPUT: output },
    });
    assert.equal(result.status, 1);
    assert.match(result.stderr, /drafts: last success 8 h ago/);
    assert.match(result.stderr, /2 problem\(s\)/);
    assert.equal(readFileSync(output, "utf8"), "stale=schedule,drafts\n");
  } finally { rmSync(root, { recursive: true, force: true }); }
});