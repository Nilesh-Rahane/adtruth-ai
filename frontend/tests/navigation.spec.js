import { test, expect } from "@playwright/test";
import { attachPageMonitors, navigateToSection } from "./helpers.js";

const SECTIONS = [
  { nav: "Overview", heading: "Executive Overview", marker: "Delivered GMV" },
  { nav: "Incrementality", heading: "Causal Incrementality (Staggered DiD)", marker: "Robustness Matrix" },
  { nav: "Campaign Analytics", heading: "Campaign Analytics", marker: "Campaign Ledger" },
  { nav: "City Performance", heading: "City Performance", marker: "City Comparison Table" },
  { nav: "Anomaly Detective", heading: "Anomaly Detective", marker: "Complete Audit Findings Register" },
  { nav: "AI Analyst", heading: "AI Analyst", marker: "Ask AdTruth AI" },
  { nav: "Business Questions", heading: "15 Business Questions", marker: "What was total GMV over the six months?" },
  { nav: "Reports", heading: "Analytical Reports", marker: "Incrementality Report" },
];

test.describe("Backend Health & All 8 Dashboard Sections", () => {
  test("backend /api/v1/health returns 200 with DuckDB tables populated", async ({ request }) => {
    const res = await request.get("/api/v1/health");
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe("ok");
    expect(body.database.exists).toBe(true);
    expect(body.database.connected).toBe(true);
    expect(body.database.tables.orders).toBeGreaterThan(0);
    expect(body.database.tables.ad_clicks).toBeGreaterThan(0);
    expect(body.database.tables.campaigns).toBeGreaterThan(0);
    expect(body.database.tables.restaurants).toBeGreaterThan(0);
    expect(body.database.tables.ad_impressions).toBeGreaterThan(0);
    expect(body.database.tables.sessions).toBeGreaterThan(0);
    expect(body.database.tables.calendar).toBeGreaterThan(0);
    expect(body.raw_data.present_count).toBe(body.raw_data.expected_count);
    expect(body.raw_data.missing_files).toEqual([]);
  });

  test("navigates across all 8 dashboard sections with zero JS/API errors and valid accessibility basics", async ({
    page,
  }) => {
    const monitor = attachPageMonitors(page);
    await page.goto("/");

    await expect(page.getByText("DuckDB Connected")).toBeVisible();

    for (const section of SECTIONS) {
      await navigateToSection(page, section.nav);
      const h1 = page.locator("h1").first();
      await expect(h1).toBeVisible();
      await expect(h1).toContainText(section.heading);
      await expect(page.getByText(section.marker).first()).toBeVisible();

      // Check broken images
      const brokenImgs = await page.evaluate(() =>
        Array.from(document.images)
          .filter((img) => !img.complete || img.naturalWidth === 0)
          .map((img) => img.src)
      );
      expect(brokenImgs).toEqual([]);

      // Check primary interactive buttons/inputs have accessible names
      const unnamedControls = await page.evaluate(() => {
        const controls = Array.from(document.querySelectorAll("button, input, select"));
        return controls
          .filter((el) => {
            const style = window.getComputedStyle(el);
            if (style.display === "none" || style.visibility === "hidden") return false;
            const aria = el.getAttribute("aria-label") || el.getAttribute("aria-labelledby");
            const placeholder = el.getAttribute("placeholder");
            const text = (el.textContent || "").trim();
            return !aria && !placeholder && !text;
          })
          .map((el) => el.outerHTML.slice(0, 120));
      });
      expect(unnamedControls).toEqual([]);
    }

    // Verify keyboard navigation between sidebar items
    const overviewBtn = page.locator("nav button:visible", { hasText: "Overview" }).first();
    await overviewBtn.focus();
    await expect(overviewBtn).toBeFocused();
    await page.keyboard.press("Tab");
    const incrementalityBtn = page.locator("nav button:visible", { hasText: "Incrementality" }).first();
    await expect(incrementalityBtn).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.locator("h1").first()).toContainText("Causal Incrementality");

    monitor.assertClean();
  });
});
