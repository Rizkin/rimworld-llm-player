/**
 * Chromium-only browser worker for OBSERVABILITY-TRUST-01.
 * Invoked by Python: node browser_harness.mjs <job.json> <out.json>
 * Never attaches to a pre-existing operator dashboard session beyond the given base URL.
 */
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

function deepGet(obj, dotted) {
  if (!dotted || dotted === "N/A_archived_no_ws") return null;
  const parts = dotted.split(".");
  let cur = obj;
  for (const p of parts) {
    if (cur == null) return null;
    cur = cur[p];
  }
  return cur;
}

async function readVisible(page, selector) {
  const loc = page.locator(selector).first();
  const count = await loc.count();
  if (count === 0) return { present: false, visible: false, text: null };
  const visible = await loc.isVisible().catch(() => false);
  if (!visible) return { present: true, visible: false, text: null };
  const text = (await loc.innerText()).replace(/\s+/g, " ").trim();
  return { present: true, visible: true, text };
}

async function main() {
  const jobPath = process.argv[2];
  const outPath = process.argv[3];
  if (!jobPath || !outPath) {
    console.error("usage: node browser_harness.mjs <job.json> <out.json>");
    process.exit(2);
  }
  const job = JSON.parse(fs.readFileSync(jobPath, "utf8"));
  const base = job.base_url.replace(/\/$/, "");
  const route = job.route || "/";
  const url = `${base}${route.startsWith("/") ? route : `/${route}`}`;
  const selectors = job.selectors || [];
  const wsListen = Boolean(job.listen_ws);
  const waitMs = job.wait_ms ?? 2500;
  const screenshotDir = job.screenshot_dir || null;
  const screenshotName = job.screenshot_name || null;

  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  const page = await context.newPage();
  const consoleErrors = [];
  const wsMessages = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => consoleErrors.push(String(err)));

  if (wsListen) {
    page.on("websocket", (ws) => {
      if (!String(ws.url()).includes("/ws/live")) return;
      ws.on("framereceived", (frame) => {
        try {
          const payload = JSON.parse(frame.payload);
          wsMessages.push({ at: new Date().toISOString(), ...payload });
        } catch {
          /* ignore */
        }
      });
    });
  }

  let navError = null;
  try {
    await page.goto(url, { waitUntil: "networkidle", timeout: 30000 });
  } catch (err) {
    navError = String(err);
  }
  await page.waitForTimeout(waitMs);

  // Optional: wait for WS state_update after external DB write signal file.
  let propagation = null;
  if (job.wait_for_tick != null) {
    const deadline = Date.now() + (job.ws_timeout_ms ?? 20000);
    const target = Number(job.wait_for_tick);
    let domUpdatedAt = null;
    let wsReceivedAt = null;
    while (Date.now() < deadline) {
      for (const msg of wsMessages) {
        const tick = deepGet(msg.data, "game.game_tick");
        if (tick === target && !wsReceivedAt) {
          wsReceivedAt = msg.at;
        }
      }
      const dayTick = await readVisible(page, "[data-testid='status-day-tick'] strong");
      if (dayTick.visible && dayTick.text && dayTick.text.includes(String(target))) {
        domUpdatedAt = new Date().toISOString();
        break;
      }
      await page.waitForTimeout(400);
    }
    propagation = {
      wait_for_tick: target,
      ws_received_at: wsReceivedAt,
      dom_updated_at: domUpdatedAt,
      ws_message_count: wsMessages.length,
      last_ws_types: wsMessages.slice(-5).map((m) => m.type),
    };
  }

  const readings = {};
  for (const sel of selectors) {
    readings[sel] = await readVisible(page, sel);
  }

  // Body text for archived banner check
  const bodyText = await page.locator("body").innerText().catch(() => "");

  let screenshotPath = null;
  if (screenshotDir && screenshotName) {
    fs.mkdirSync(screenshotDir, { recursive: true });
    screenshotPath = path.join(screenshotDir, screenshotName);
    await page.screenshot({ path: screenshotPath, fullPage: true });
  }

  await browser.close();

  const latestWs = [...wsMessages].reverse().find((m) => m.data) || null;
  const out = {
    url,
    nav_error: navError,
    console_errors: consoleErrors,
    readings,
    body_text_excerpt: bodyText.slice(0, 2000),
    ws_messages: wsMessages.slice(-20),
    latest_ws_data: latestWs ? latestWs.data : null,
    latest_ws_type: latestWs ? latestWs.type : null,
    propagation,
    screenshot_path: screenshotPath,
  };
  fs.writeFileSync(outPath, JSON.stringify(out, null, 2), "utf8");
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
