// PreToolUse 훅: git commit · push 에 저장소에 올리면 안 되는 파일이 들어 있으면 막는다(CLAUDE.md 5장).
// .gitignore 가 1차로 막지만 `git add -f` 나 추적 중인 파일은 지나간다. 막으면 종료 코드 2 + 사유(stderr).
import { execFileSync } from "node:child_process";

const FORBIDDEN = [/^\.env$/, /^data\//, /^test_data\//, /^gitignore file\//, /^기본사항 정리\.md$/, /^offline\//, /^dist\//, /^llm-server\/data\//, /^llm-server\/\.env$/];

let raw = "";
process.stdin.setEncoding("utf8");
for await (const chunk of process.stdin) raw += chunk;

let command = "";
try { command = JSON.parse(raw).tool_input?.command || ""; } catch { process.exit(0); }
const wantsCommit = /\bgit\b[^\n;&|]*\bcommit\b/.test(command);
const wantsPush = /\bgit\b[^\n;&|]*\bpush\b/.test(command);
if (!wantsCommit && !wantsPush) process.exit(0);

const git = (...args) => {
  try {
    return execFileSync("git", ["-c", "core.quotepath=off", ...args], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
  } catch { return ""; }
};
const names = new Set();
if (wantsCommit) git("diff", "--cached", "--name-only").split("\n").forEach((f) => names.add(f.trim()));
if (wantsPush) git("diff", "--name-only", "@{upstream}...HEAD").split("\n").forEach((f) => names.add(f.trim()));

const bad = [...names].filter((f) => f && FORBIDDEN.some((re) => re.test(f)));
if (bad.length) {
  process.stderr.write(`저장소에 올리면 안 되는 파일이 들어 있어 막았습니다(CLAUDE.md 5장): ${bad.slice(0, 10).join(", ")}\n이 파일을 빼고(git restore --staged <파일>) 다시 하세요.\n`);
  process.exit(2);
}
