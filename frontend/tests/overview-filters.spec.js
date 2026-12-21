import { test, expect } from "@playwright/test";
import { attachPageMonitors } from "./helpers.js";

test.describe("Overview Filters & Scope Badges", () => {
  test("displays Full Panel vs Filtered View badges and responds accurately to City, Objective, Week, and Reset filters", async ({
    page,
    request,
  }) => {
    const monitor = attachPageMonitors(page);

    // Fetch ground-truth API responses directly for assertions
    const allRes = await request.get("/api/v1/analytics/overview");
    expect(allRes.ok()).toBe(true);
    const allJson = await allRes.json();

    const kolRes = await request.get("/api/v1/analytics/overview?city=Kolkata");
    expect(kolRes.ok()).toBe(true);
    const kolJson = await kolRes.json();

    const wkObjRes = await request.get(
      "/api/v1/analytics/overview?objective=orders&start_week=19&end_week=23"
    );
    expect(wkObjRes.ok()).toBe(true);
    const wkObjJson = await wkObjRes.json();

    await page.goto("/");
    await expect(page.locator("h1").first()).toContainText("Executive Overview");

    // Unfiltered baseline: all 12 scope badges (6 KPI cards + 6 charts) show Full Panel
    await expect(page.getByText("Full Panel")).toHaveCount(12);
    await expect(page.getByText("Filtered View")).toHaveCount(0);

    // Verify causal headline ROAS matches API
    const expectedHeadlineRoas = `${allJson.causal_incrementality.incremental_roas.estimate.toFixed(2)}x`;
    await expect(page.getByText(expectedHeadlineRoas).first()).toBeVisible();

    // 1. Apply City filter: Kolkata
    const citySelect = page.getByLabel("Filter by city");
    await citySelect.selectOption("Kolkata");
    await expect(citySelect).toHaveValue("Kolkata");

    // Wait for filtered response to render:
    // 3 KPIs (Delivered GMV, Total Ad Spend, Boost Restaurants) + 3 charts (GMV Trend, Orders Trend, Top Campaigns) = 6 Filtered View badges
    await expect(page.getByText("Filtered View")).toHaveCount(6);
    // 3 causal KPIs + 3 full-panel charts = 6 Full Panel badges
    await expect(page.getByText("Full Panel")).toHaveCount(6);

    // Verify Kolkata filtered Boost restaurants count matches API
    await expect(
      page.getByText(`of ${kolJson.summary.total_restaurants.toLocaleString("en-IN")} restaurants in view`)
    ).toBeVisible();
    // Causal Full Panel Incremental ROAS remains unchanged
    await expect(page.getByText(expectedHeadlineRoas).first()).toBeVisible();

    // 2. Reset filters
    await page.getByRole("button", { name: "Reset" }).click();
    await expect(citySelect).toHaveValue("");
    await expect(page.getByText("Full Panel")).toHaveCount(12);
    await expect(page.getByText("Filtered View")).toHaveCount(0);

    // 3. Apply Week range only (W19..W23) — Top Campaigns must remain Full Panel and disclose week-filter limitation
    await page.getByLabel("Start week").selectOption("19");
    await page.getByLabel("End week").selectOption("23");

    // 3 KPIs + 2 trend charts = 5 Filtered View; Top Campaigns stays Full Panel (total 7 Full Panel)
    await expect(page.getByText("Filtered View")).toHaveCount(5);
    await expect(page.getByText("Full Panel")).toHaveCount(7);
    await expect(page.getByText("ignores week filter")).toBeVisible();

    // 4. Add Objective filter: orders
    await page.getByLabel("Filter by objective").selectOption("orders");
    await expect(page.getByText("Filtered View")).toHaveCount(6);
    await expect(page.getByText("Full Panel")).toHaveCount(6);
    await expect(
      page.getByText(
        `of ${wkObjJson.summary.total_restaurants.toLocaleString("en-IN")} restaurants in view`
      )
    ).toBeVisible();

    monitor.assertClean();
  });

  test("handles empty campaign filter results gracefully without crashing", async ({ page }) => {
    const monitor = attachPageMonitors(page);

    // Intercept campaigns endpoint for an impossible empty slice to verify graceful empty handling
    await page.route("**/api/v1/analytics/campaigns*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          summary: {
            campaign_count: 0,
            orders_objective_count: 0,
            visibility_objective_count: 0,
            ended_early_count: 0,
            avg_duration_days: 0,
            avg_cpc_bid_inr: 0,
            avg_daily_budget_inr: 0,
          },
          filters: { city: "Kolkata", objective: "visibility", limit: 100 },
          returned_count: 0,
          campaigns: [],
          definitions: {},
          caveats: [],
        }),
      });
    });

    await page.goto("/");
    await page.locator("nav button:visible", { hasText: "Campaign Analytics" }).first().click();
    await expect(page.locator("h1").first()).toContainText("Campaign Analytics");
    await expect(page.getByText("No matching records")).toBeVisible();

    monitor.assertClean();
  });
});
