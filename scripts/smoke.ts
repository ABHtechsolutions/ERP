// End-to-end check in a real browser: `npm run build`, then `npm run smoke`.
// Starts its own server on port 3100 (SMOKE_PORT changes it) with a temporary copy of the sample data, and stops it afterwards.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { AUDIT, launch, type Browser } from "./browser.ts";
import { flows, routes } from "./smoke-cases.ts";

const PORT = Number(process.env.SMOKE_PORT ?? 3100);
const base = `http://localhost:${PORT}`;
const data = mkdtempSync(path.join(tmpdir(), "portal-smoke-"));
const shots = process.env.SHOTS;
if (shots) mkdirSync(shots, { recursive: true });

if (await fetch(base).then(() => true, () => false)) throw new Error(`Port ${PORT} is already in use.`);
let log = "";
const server = spawn(process.execPath, ["node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", String(PORT)], {
  env: { ...process.env, DATA_SOURCE: "sample", DATA_DIR: path.join(data, "store"), APP_URL: base, SESSION_SECRET: "", RAZORPAY_KEY_ID: "", NEXT_TELEMETRY_DISABLED: "1" },
});
server.stdout.on("data", (c) => (log += c));
server.stderr.on("data", (c) => (log += c));

const failures: string[] = [];
let browser: Browser | undefined;
try {
  let up = false;
  for (let i = 0; i < 100 && !up && server.exitCode === null; i++) {
    up = await fetch(`${base}/login`).then((r) => r.ok, () => false);
    if (!up) await new Promise((r) => setTimeout(r, 200));
  }
  if (!up) throw new Error(`The test server did not start. Run "npm run build" first.\n${log.slice(-600)}`);
  browser = await launch(base);
  await browser.viewport(390, 844);

  for (const [name, flow] of flows) {
    try {
      await flow(browser, () => log);
      console.log(`PASS  ${name}`);
    } catch (error) {
      failures.push(name);
      console.log(`FAIL  ${name}\n      ${(error as Error).message.replace(/\n/g, "\n      ")}`);
    }
  }

  // The checks run in the light theme unless SMOKE_THEME=dark.
  await browser.evaluate(`document.cookie = "theme=${process.env.SMOKE_THEME ?? "light"}; path=/"`);
  for (const [width, height] of [[320, 640], [375, 812], [390, 844], [430, 932], [768, 1024], [1024, 768], [1280, 800], [1440, 900], [1920, 1080], [2560, 1440]]) {
    await browser.viewport(width, height);
    let clean = 0;
    for (const route of routes) {
      try {
        await browser.goto(route);
        const text = await browser.evaluate<string>("document.body.innerText");
        const issues = await browser.evaluate<string[]>(AUDIT);
        if (/Page not found|This page could not load/.test(text)) issues.unshift("error page");
        if (issues.length) { failures.push(`${width}px ${route}`); console.log(`FAIL  ${width}px ${route}: ${issues.slice(0, 6).join(" | ")}`); }
        else clean++;
        if (shots) await browser.screenshot(path.join(shots, `${width}${route.replace(/[^a-z0-9]+/gi, "_")}.png`));
      } catch (error) {
        failures.push(`${width}px ${route}`);
        console.log(`FAIL  ${width}px ${route}: ${(error as Error).message.split("\n")[0]}`);
      }
    }
    console.log(`${clean}/${routes.length} screens clean at ${width}px`);
  }
  if (browser.problems.length) {
    failures.push("browser errors");
    console.log(`FAIL  browser errors:\n  ${[...new Set(browser.problems)].slice(0, 12).join("\n  ")}`);
  }
} finally {
  await browser?.close();
  server.kill();
  rmSync(data, { recursive: true, force: true });
}
const serverErrors = log.split("\n").filter((l) => /Error|⨯/.test(l) && !l.includes("agentUpgrade"));
if (serverErrors.length) console.log(`Server log errors:\n  ${serverErrors.slice(0, 10).join("\n  ")}`);
console.log(failures.length ? `\n${failures.length} problem(s).` : "\nAll browser checks passed.");
process.exit(failures.length || serverErrors.length ? 1 : 0);
