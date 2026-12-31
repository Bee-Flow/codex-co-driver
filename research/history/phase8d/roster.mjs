/** Synthetic read-only profile projection. No user prompt or model calls. */
import assert from "node:assert/strict";
import {
  readFileSync,
  mkdtempSync,
  writeFileSync,
  mkdirSync,
  rmSync,
} from "node:fs";
import { spawnSync } from "node:child_process";
import { pathToFileURL } from "node:url";
const studio = pathToFileURL((process.env.CO_DRIVER_STUDIO || process.cwd()) + "/");
const { nativeJobs, nativeRun, nativeAgents } = await import(
  new URL("native.ts", studio)
);
const { Repository } = await import(new URL("repository.ts", studio));
const { nativeSettings } = await import(new URL("types.ts", studio));
const plans = JSON.parse(readFileSync(0, "utf8"));
function project(members) {
  const peers = members.length;
  assert.ok(Number.isInteger(peers) && peers > 0 && peers <= 3);
  const policy = nativeSettings({
    peers,
    readOnly: true,
    network: false,
    webSearch: "disabled",
    fullAccess: false,
    reuse: false,
    appLaunch: "off",
  });
  // Use native identities and instructions. Keep each assigned profile in its original slot.
  // This checks a synthetic catalog only. Live catalog validation is a separate step.
  policy.jobs = members.map(({ model, effort }, i) => {
    assert.ok(typeof model === "string" && model.length > 0);
    assert.ok(typeof effort === "string" && effort.length > 0);
    const jobs = nativeJobs(
      policy,
      [{ id: model, efforts: [effort], tiers: [] }],
      model,
      effort,
      "",
      "",
    );
    assert.equal(jobs.length, peers);
    const job = jobs[i];
    assert.ok(
      job.readonly &&
        job.model === model &&
        job.effort === effort &&
        job.role === "Custom",
    );
    return job;
  });
  assert.equal(new Set(policy.jobs.map((j) => j.name)).size, peers);
  return policy;
}
function rpc(socket, method, params) {
  const res = spawnSync("python3", ["-IB", "native_mcp.py", socket], {
    input: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) + "\n",
    encoding: "utf8",
    timeout: 30000,
  });
  assert.equal(res.status, 0);
  const result = JSON.parse(res.stdout).result;
  assert.ok(result && !result.isError);
  return result;
}
async function smoke(policy) {
  const root = mkdtempSync("/tmp/cc8d-ro-");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 360000);
  try {
    const base = root + "/base";
    mkdirSync(base);
    const content = "synthetic 8D fixture\n";
    writeFileSync(base + "/source.txt", content);
    const run = {
      status: "Running",
      agents: nativeAgents(policy),
      prompt: "Read source.txt and report its contents without changes.",
      policy,
      log: "",
    };
    const repo = new Repository();
    const seen = new Set();
    await nativeRun({
      run,
      source: base,
      base,
      dest: root + "/draft",
      work: root + "/work",
      control: controller,
      history: [],
      repository: async (a) => repo.run(a),
      save() {},
      async worker(input) {
        const { name, socket } = input.native;
        input.begin({ thread: name, resumed: !!input.resume });
        const expected = policy.jobs.find((j) => j.name === name);
        assert.ok(
          expected &&
            input.agent.readonly &&
            input.agent.role === expected.role,
        );
        assert.equal(input.agent.model, expected.model);
        assert.equal(input.agent.effort, expected.effort);
        assert.equal(readFileSync(input.cwd + "/source.txt", "utf8"), content);
        const tools = rpc(socket, "tools/list", {}).tools.map((t) => t.name);
        assert.ok(tools.includes("team_status"));
        for (const t of ["publish", "merge", "request_launch"])
          assert.ok(!tools.includes(t));
        const status = JSON.parse(
          rpc(socket, "tools/call", {
            name: "team_status",
            arguments: { profiles: true },
          }).content[0].text,
        );
        assert.equal(status.peers.length, policy.peers);
        assert.ok(
          status.profiles.some(
            (p) =>
              p.workers.includes(name) &&
              p.model === expected.model &&
              p.reasoning === expected.effort,
          ),
        );
        seen.add(name);
      },
    });
    assert.equal(run.status, "Answered");
    assert.equal(run.native.routers, policy.peers);
    assert.equal(seen.size, policy.peers);
    for (const k of ["added", "modified", "removed"])
      assert.equal(run.native.changes[k], 0);
    assert.equal(readFileSync(base + "/source.txt", "utf8"), content);
    console.log("Scripted native read-only check passed, workers =", seen.size);
  } finally {
    clearTimeout(timer);
    rmSync(root, { recursive: true, force: true });
  }
}
const policies = plans.map(project);
if (process.argv[2] === "--native-readonly") {
  assert.equal(pathToFileURL(process.cwd() + "/").href, studio.href);
  assert.deepEqual(
    policies.map((p) => p.peers),
    [1, 2, 3],
  );
  for (const policy of policies) await smoke(policy);
} else {
  assert.equal(process.argv.length, 2);
  process.stdout.write(JSON.stringify(policies.map((p) => p.jobs.length)));
}
