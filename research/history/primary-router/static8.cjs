"use strict";
// Trusted runner in a disposable namespace. The browser only sees fetched bytes.
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const suite = JSON.parse(fs.readFileSync(0, "utf8"));
const origin = "https://fixture.invalid";
const mime = {
  html: "text/html; charset=utf-8",
  js: "text/javascript",
  mjs: "text/javascript",
  css: "text/css",
  svg: "image/svg+xml",
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  webp: "image/webp",
  ico: "image/x-icon",
  woff2: "font/woff2",
};
const used = new Set();
let phase = "layout";
function requireTrue(value) {
  if (!value) throw new Error(phase);
}

async function layout(page, width, reduced) {
  phase = "layout";
  requireTrue(
    await page.evaluate((width) => {
      return (
        window.innerWidth === width &&
        document.documentElement.scrollWidth <= width + 1 &&
        Boolean(
          document.body.innerText.trim() ||
          document.querySelector("canvas,svg,img"),
        )
      );
    }, width),
  );
  if (reduced) {
    phase = "motion";
    requireTrue(
      await page.evaluate(
        () =>
          window.matchMedia("(prefers-reduced-motion: reduce)").matches &&
          !document
            .getAnimations()
            .some(
              (a) =>
                a.playState === "running" &&
                a.effect.getComputedTiming().activeDuration > 20,
            ),
      ),
    );
  }
}

async function scenario(browser, mobile, keyboard) {
  const width = mobile ? 390 : 1440;
  const context = await browser.newContext({
    viewport: { width, height: mobile ? 844 : 900 },
    isMobile: mobile,
    hasTouch: mobile,
    reducedMotion: keyboard ? "reduce" : "no-preference",
    serviceWorkers: "block",
    acceptDownloads: false,
    offline: true,
  });
  const page = await context.newPage();
  const problems = [];
  try {
    page.setDefaultTimeout(2500);
    page.on("pageerror", () => problems.push("uncaught"));
    page.on("popup", () => problems.push("popup"));
    page.on("requestfailed", () => problems.push("failed"));
    await context.route("**/*", (route) => {
      const req = route.request(),
        url = new URL(req.url());
      const file = url.pathname.slice(1);
      if (
        req.method() !== "GET" ||
        url.origin !== origin ||
        !Object.hasOwn(suite.files, file)
      ) {
        problems.push("unexpected request");
        return route.abort();
      }
      used.add(file);
      return route.fulfill({
        body: Buffer.from(suite.files[file], "base64"),
        contentType: mime[path.extname(file).slice(1)],
        headers: {
          "Content-Security-Policy":
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; worker-src 'none'; frame-src 'none'; object-src 'none'; form-action 'none'; base-uri 'none'",
        },
      });
    });
    phase = "resources";
    await page.goto(origin + "/index.html");
    requireTrue(!problems.length);
    await layout(page, width, keyboard);
    const exp = suite.expect;
    phase = keyboard ? "keyboard" : "interaction";
    const button = exp
      ? page.locator("#" + exp.button)
      : page.getByRole("button").first();
    if (exp || (await button.isVisible())) {
      const output = exp ? page.locator("#" + exp.output) : null;
      if (output)
        requireTrue(
          (await output.isVisible()) &&
            (await output.innerText()).trim() === exp.before,
        );
      if (keyboard) {
        for (let i = 0; i < 16; i++) {
          await page.keyboard.press("Tab");
          if (await button.evaluate((el) => el === document.activeElement))
            break;
        }
        requireTrue(
          (await button.isVisible()) &&
            (await button.evaluate((el) => el === document.activeElement)),
        );
        await page.keyboard.press("Enter");
      } else if (mobile) await button.tap();
      else await button.click();
      if (output)
        requireTrue(
          (await output.isVisible()) &&
            (await output.innerText()).trim() === exp.after,
        );
      await layout(page, width, keyboard);
    }
    phase = "resources";
    requireTrue(!problems.length && page.url() === origin + "/index.html");
  } finally {
    await context.close();
  }
}

async function run() {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const mobile of [false, true])
      for (const keyboard of [false, true])
        await scenario(browser, mobile, keyboard);
    return suite.expect && suite.changed.every((name) => used.has(name))
      ? "pass"
      : "partial";
  } catch {
    return phase;
  } finally {
    await browser.close();
  }
}
run()
  .then((result) => console.log(result))
  .catch(() => {
    process.exitCode = 2;
  });
