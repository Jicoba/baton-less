// PostToolUse 훅: 오탐이 쉽게 되살아나는 규칙 파일을 고치면 바로 짧은 시험을 돌린다(실패하면 작업자에게 알린다).
//   app/handover/dates.py        → tests/test_dates.py(DB 를 쓰는 전체 흐름 시험은 뺀다)
//   web/js/pages/handover_model.js → tests/handover_check.mjs
// 전체 시험은 uv run pytest 로 따로 돌린다.
import { spawnSync } from "node:child_process";
import path from "node:path";

let raw = "";
process.stdin.setEncoding("utf8");
for await (const chunk of process.stdin) raw += chunk;

let file = "";
try { file = JSON.parse(raw).tool_input?.file_path || ""; } catch { process.exit(0); }
const name = file.replace(/\\/g, "/").toLowerCase();
const root = process.env.CLAUDE_PROJECT_DIR || path.resolve(import.meta.dirname, "..", "..");

const run = (cmd, args) => spawnSync(cmd, args, { cwd: root, encoding: "utf8", shell: process.platform === "win32", env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
let result = null;
if (name.endsWith("app/handover/dates.py")) {
  result = run("uv", ["run", "pytest", "tests/test_dates.py", "-q", "--no-header", "--tb=line", "--deselect=tests/test_dates.py::test_false_dates_never_reach_handover_or_calendar"]);
} else if (name.endsWith("web/js/pages/handover_model.js")) {
  result = run("node", ["tests/handover_check.mjs"]);
}
if (result && result.status !== 0) {
  const lines = `${result.stdout || ""}\n${result.stderr || ""}`.split("\n").filter(Boolean);
  const hits = lines.filter((l) => /^E |FAILED|AssertionError|Error/.test(l));
  const out = (hits.length ? hits : lines.slice(-8)).slice(0, 12).join("\n");
  process.stderr.write(`규칙 시험이 실패했습니다(.claude/hooks/check_rules.mjs):\n${out}\n`);
  process.exit(2);  // PostToolUse 에서 2 는 위 글을 작업자에게 돌려준다
}
