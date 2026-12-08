// A very small Chrome DevTools Protocol client, so the smoke test needs no extra packages.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const CHROME = process.env.CHROME_PATH ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

export async function launch(base: string) {
  const profile = mkdtempSync(path.join(tmpdir(), "portal-chrome-"));
  const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
    "--no-default-browser-check", "--disable-background-networking", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
  const endpoint = await new Promise<string>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Chrome did not start. Set CHROME_PATH.")), 20_000);
    chrome.stderr.on("data", (chunk) => {
      const match = /DevTools listening on (ws:\/\/\S+)/.exec(String(chunk));
      if (match) { clearTimeout(timer); resolve(match[1]); }
    });
    chrome.on("error", reject);
  });
  const socket = new WebSocket(endpoint);
  await new Promise((resolve) => socket.addEventListener("open", resolve));

  let next = 0;
  const waiting = new Map<number, { resolve: (v: never) => void; reject: (e: Error) => void }>();
  const problems: string[] = [];
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(String(event.data));
    if (message.id) {
      const entry = waiting.get(message.id);
      waiting.delete(message.id);
      if (message.error) entry?.reject(new Error(message.error.message));
      else entry?.resolve(message.result as never);
    } else if (message.method === "Runtime.exceptionThrown") problems.push(`exception: ${message.params.exceptionDetails.exception?.description?.split("\n")[0]}`);
    else if (message.method === "Runtime.consoleAPICalled" && message.params.type === "error") problems.push(`console: ${String(message.params.args[0]?.value ?? message.params.args[0]?.description).slice(0, 200)}`);
    else if (message.method === "Network.responseReceived" && message.params.response.status >= 500) problems.push(`HTTP ${message.params.response.status} ${message.params.response.url}`);
  });
  const raw = <T>(method: string, params: object = {}, sessionId?: string) => new Promise<T>((resolve, reject) => {
    const id = ++next;
    waiting.set(id, { resolve: resolve as never, reject });
    socket.send(JSON.stringify({ id, method, params, sessionId }));
  });
  const { targetId } = await raw<{ targetId: string }>("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await raw<{ sessionId: string }>("Target.attachToTarget", { targetId, flatten: true });
  const send = <T = unknown>(method: string, params: object = {}) => raw<T>(method, params, sessionId);
  for (const domain of ["Page", "Runtime", "Network", "DOM"]) await send(`${domain}.enable`);

  const evaluate = async <T>(expression: string): Promise<T> => {
    const { result, exceptionDetails } = await send<{ result: { value: T }; exceptionDetails?: { exception?: { description?: string } } }>(
      "Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? "evaluate failed");
    return result.value;
  };
  const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
  const waitFor = async (expression: string, what: string, timeout = 20_000) => {
    const end = Date.now() + timeout;
    while (Date.now() < end) {
      try { if (await evaluate<boolean>(expression)) return; } catch { /* page is navigating */ }
      await pause(100);
    }
    const text = await evaluate<string>("document.body.innerText").catch(() => "");
    throw new Error(`Timed out waiting for ${what}. At ${await evaluate<string>("location.pathname")}:\n${text.slice(0, 700)}`);
  };
  const hydrated = "[...document.querySelectorAll('button,input,a')].some(e => Object.keys(e).some(k => k.startsWith('__reactProps')))";
  const ready = () => waitFor(`document.readyState === 'complete' && !document.body.innerText.includes('Loading…') && ${hydrated}`, "the page to be ready");
  const q = (value: string) => JSON.stringify(value);

  return {
    send, evaluate, waitFor, pause, problems,
    async viewport(width: number, height: number) {
      await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: width < 700 });
    },
    async goto(route: string) {
      await send("Page.navigate", { url: base + route });
      await pause(50);
      await ready();
    },
    path: () => evaluate<string>("location.pathname + location.search"),
    has: (text: string) => waitFor(`document.body.innerText.includes(${q(text)})`, `text "${text}"`),
    at: (pathname: string) => waitFor(`location.pathname === ${q(pathname)} && !document.body.innerText.includes('Loading…') && ${hydrated}`, `route ${pathname}`),
    async click(text: string, index = 0) {
      const find = `[...document.querySelectorAll('a,button,summary')].filter(e => e.textContent.trim() === ${q(text)} && e.checkVisibility() && !e.disabled)[${index}]`;
      await waitFor(`(() => { const e = ${find}; return !!e && (e.tagName === 'SUMMARY' || Object.keys(e).some(k => k.startsWith('__reactProps'))); })()`, `button or link "${text}"`);
      await evaluate(`${find}.click()`);
    },
    async fill(label: string, value: string) {
      const find = `(() => { const l = [...document.querySelectorAll('label')].find(l => l.textContent.trim() === ${q(label)} && l.checkVisibility()); return l && (l.control ?? document.getElementById(l.htmlFor)); })()`;
      await waitFor(`!!${find} && Object.keys(${find}).some(k => k.startsWith('__reactProps'))`, `field "${label}"`);
      await evaluate(`(() => { const el = ${find};
        const value = el.tagName === 'SELECT' && ${q(value)} === '#first' ? el.options[1].value : ${q(value)};
        Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, value);
        el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); })()`);
    },
    async chooseFile(name: string, content: string | Buffer) {
      const file = path.join(profile, name);
      writeFileSync(file, content);
      await waitFor("!!document.querySelector('input[type=file]')", "a file input");
      const { root } = await send<{ root: { nodeId: number } }>("DOM.getDocument", { depth: -1 });
      const { nodeId } = await send<{ nodeId: number }>("DOM.querySelector", { nodeId: root.nodeId, selector: "input[type=file]" });
      await send("DOM.setFileInputFiles", { files: [file], nodeId });
    },
    async screenshot(file: string) {
      const { data } = await send<{ data: string }>("Page.captureScreenshot", { format: "png" });
      writeFileSync(file, Buffer.from(data, "base64"));
    },
    async close() {
      socket.close();
      const closed = new Promise((resolve) => chrome.once("exit", resolve));
      chrome.kill();
      await closed;
      rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
    },
  };
}
export type Browser = Awaited<ReturnType<typeof launch>>;

/** Basic accessibility and layout checks, run inside the page. */
export const AUDIT = `(() => {
  const issues = [];
  const visible = (e) => e.checkVisibility() && e.getBoundingClientRect().width > 1;
  if (document.querySelectorAll('h1').length !== 1) issues.push('needs exactly one h1');
  if (document.documentElement.scrollWidth > innerWidth + 1) issues.push('scrolls sideways: ' + document.documentElement.scrollWidth);
  for (const e of document.querySelectorAll('input:not([type=hidden]),select,textarea'))
    if (!e.labels?.length && !e.getAttribute('aria-label')) issues.push('field without label: ' + e.name);
  for (const e of document.querySelectorAll('a,button,summary'))
    if (visible(e) && !(e.textContent.trim() || e.getAttribute('aria-label'))) issues.push('control without a name: ' + e.outerHTML.slice(0, 80));
  for (const e of document.querySelectorAll('a,button,summary,select,input:not([type=hidden]):not([type=checkbox])')) {
    if (!visible(e) || e.closest('.sr-only, p, dd') || e.classList.contains('sr-only') || e.closest('nextjs-portal')) continue;
    const h = e.getBoundingClientRect().height;
    if (h < 43.5) issues.push('target under 44px (' + Math.round(h) + '): ' + (e.textContent.trim() || e.name || e.getAttribute('aria-label')).slice(0, 40));
  }
  const rgb = (c) => (c.match(/[\\d.]+/g) || []).map(Number);
  const light = ([r, g, b]) => { const f = (v) => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const background = (e) => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length && c[3] !== 0) return c; } return [255, 255, 255]; };
  for (const e of document.body.querySelectorAll('*')) {
    if (![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) || !visible(e) || e.closest(':disabled, option, .sr-only')) continue;
    const s = getComputedStyle(e), a = light(rgb(s.color)), b = light(background(e));
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < (parseFloat(s.fontSize) >= 24 ? 3 : 4.5)) issues.push('contrast ' + ratio.toFixed(2) + ': ' + e.textContent.trim().slice(0, 40));
  }
  return [...new Set(issues)];
})()`;
