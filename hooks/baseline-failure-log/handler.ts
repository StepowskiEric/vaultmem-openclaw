import { appendFile, mkdir } from "node:fs/promises";
import { dirname, join } from "node:path";

const defaultLogPath = join(
  process.env.HOME || "",
  ".openclaw",
  "workspace",
  "memory",
  "baseline_failure_events.jsonl",
);

type HookEvent = {
  type?: string;
  action?: string;
  commandSource?: string;
};

export default async function baselineFailureLog(event: HookEvent): Promise<void> {
  const eventType = String(event?.type || "").trim();
  if (eventType !== "command") {
    return;
  }

  const action = String(event?.action || "").trim() || "unknown";
  const source = String(event?.commandSource || "").trim() || "unknown";
  const isInterruption = action === "stop" || action === "reset";
  const severity = isInterruption ? "error" : "info";
  const signal = isInterruption ? "session_interruption" : "command_activity";

  const row = {
    timestamp: new Date().toISOString(),
    event: `command:${action}`,
    action,
    severity,
    signal,
    source,
  };

  const logPath = process.env.OPENCLAW_BASELINE_FAILURE_LOG || defaultLogPath;
  await mkdir(dirname(logPath), { recursive: true });
  await appendFile(logPath, `${JSON.stringify(row)}\n`, "utf8");
}
