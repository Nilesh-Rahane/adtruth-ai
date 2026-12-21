import { expect } from "@playwright/test";

export function attachPageMonitors(page) {
  const pageErrors = [];
  const consoleErrors = [];
  const failedApiResponses = [];

  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });

  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });

  page.on("response", (res) => {
    if (res.url().includes("/api/") && res.status() >= 400) {
      failedApiResponses.push(`${res.status()} ${res.url()}`);
    }
  });

  return {
    assertClean() {
      expect(pageErrors, "Uncaught browser JS errors").toEqual([]);
      expect(consoleErrors, "Browser console.error messages").toEqual([]);
      expect(failedApiResponses, "Failed /api/ responses").toEqual([]);
    },
  };
}

export async function navigateToSection(page, navLabel) {
  const mobileToggle = page.getByRole("button", { name: "Open navigation" });
  if (await mobileToggle.isVisible()) {
    await mobileToggle.click();
  }
  const navBtn = page.locator(`nav button:visible`, { hasText: navLabel }).first();
  await expect(navBtn).toBeVisible();
  await navBtn.click();
}

export async function expectVisibleCharts(page, minCharts = 1) {
  const surfaces = page.locator("div.recharts-wrapper > svg.recharts-surface");
  await expect
    .poll(async () => await surfaces.count(), { timeout: 15_000 })
    .toBeGreaterThanOrEqual(minCharts);

  const count = await surfaces.count();
  for (let i = 0; i < count; i++) {
    const box = await surfaces.nth(i).boundingBox();
    expect(box, `Chart #${i} should have non-zero bounding box`).not.toBeNull();
    expect(box.width).toBeGreaterThan(40);
    expect(box.height).toBeGreaterThan(40);
  }
}
