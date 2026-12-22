import { test, expect } from "@playwright/test";
import { navigateToSection, expectVisibleCharts } from "./helpers.js";

const TREATED_PORTAL_DATA = {
  restaurant: {
    restaurant_id: "RAHM001",
    name: "Ahm Healthy Kitchen 1",
    city: "Ahmedabad",
    cuisine: "Healthy",
    rating: 4.1,
    onboarded_at: "2024-08-24",
    wave_launch_date: "2026-07-27",
    participated_in_boost: true,
  },
  summary: {
    delivered_orders: 902,
    delivered_gmv_inr: 499666.0,
    ad_spend_inr: 15435.6,
    ad_clicks: 1589,
    impressions: 46958,
    viewable_impressions: 30234,
    viewable_ctr: 0.052557,
    attributed_orders_24h: 86,
    attributed_gmv_24h_inr: 47274.0,
    click_attributed_roas: 3.0627,
    roas_type: "observational_24h_last_click",
  },
  campaign: {
    campaign_id: "CMP0310",
    objective: "orders",
    start_date: "2026-08-06",
    end_date: "2026-09-20",
    duration_days: 46,
    cpc_bid_inr: 10.48,
    daily_budget_inr: 800,
    status: "completed_early",
  },
  weekly_performance: [
    {
      dataset_week: 1,
      iso_week: "2026-W15",
      week_start_date: "2026-04-06",
      delivered_orders: 34,
      delivered_gmv_inr: 21156.0,
      ad_clicks: 0,
      ad_spend_inr: 0.0,
      impressions: 0,
      viewable_impressions: 0,
      attributed_orders_24h: 0,
      attributed_gmv_24h_inr: 0.0,
      is_active_campaign_week: false,
    },
    {
      dataset_week: 19,
      iso_week: "2026-W33",
      week_start_date: "2026-08-10",
      delivered_orders: 42,
      delivered_gmv_inr: 25400.0,
      ad_clicks: 150,
      ad_spend_inr: 1450.0,
      impressions: 4200,
      viewable_impressions: 2900,
      attributed_orders_24h: 9,
      attributed_gmv_24h_inr: 4950.0,
      is_active_campaign_week: true,
    },
  ],
  platform_causal_context: {
    scope: "platform_wide_not_restaurant_level",
    platform_causal_iroas: 0.9973,
    platform_causal_iroas_ci_95: [0.7559, 1.2745],
    platform_incremental_orders: 13501,
    platform_incremental_gmv_inr: 7752444,
  },
};

const ZERO_SPEND_PORTAL_DATA = {
  restaurant: {
    restaurant_id: "RAHM000",
    name: "Ahm Chinese Kitchen 0",
    city: "Ahmedabad",
    cuisine: "Chinese",
    rating: 3.2,
    onboarded_at: "2024-06-03",
    wave_launch_date: "2026-07-27",
    participated_in_boost: false,
  },
  summary: {
    delivered_orders: 652,
    delivered_gmv_inr: 452825.0,
    ad_spend_inr: 0.0,
    ad_clicks: 0,
    impressions: 0,
    viewable_impressions: 0,
    viewable_ctr: null,
    attributed_orders_24h: 0,
    attributed_gmv_24h_inr: 0.0,
    click_attributed_roas: null,
    roas_type: "observational_24h_last_click",
  },
  campaign: null,
  weekly_performance: [
    {
      dataset_week: 1,
      iso_week: "2026-W15",
      week_start_date: "2026-04-06",
      delivered_orders: 25,
      delivered_gmv_inr: 17400.0,
      ad_clicks: 0,
      ad_spend_inr: 0.0,
      impressions: 0,
      viewable_impressions: 0,
      attributed_orders_24h: 0,
      attributed_gmv_24h_inr: 0.0,
      is_active_campaign_week: false,
    },
  ],
  platform_causal_context: TREATED_PORTAL_DATA.platform_causal_context,
};

test.describe("Restaurant Portal Frontend", () => {
  test("login validation, invalid code error, treated dashboard, causal labels, chart, and logout", async ({
    page,
  }) => {
    let loggedIn = false;

    await page.route("**/api/v1/restaurant/portal", async (route) => {
      if (!loggedIn) {
        await route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Auth required" }) });
      } else {
        await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(TREATED_PORTAL_DATA) });
      }
    });

    await page.route("**/api/v1/restaurant/session", async (route) => {
      const body = route.request().postDataJSON();
      if (body.access_code === "bad-code") {
        await route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Invalid restaurant portal access code." }) });
        return;
      }
      loggedIn = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ authenticated: true, restaurant: TREATED_PORTAL_DATA.restaurant, expires_at: 1999999999 }),
      });
    });

    await page.route("**/api/v1/restaurant/logout", async (route) => {
      loggedIn = false;
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ authenticated: false }) });
    });

    await page.goto("/");
    await navigateToSection(page, "Restaurant Portal");

    // 401 shows login screen
    await expect(page.getByRole("heading", { name: "Restaurant Partner Portal" })).toBeVisible();
    await expect(page.getByText("Demo Authentication:")).toBeVisible();

    // Empty input validation
    await page.getByRole("button", { name: "Open My Restaurant Portal" }).click();
    await expect(page.getByText("Please enter your Restaurant ID")).toBeVisible();

    // Wrong code error
    await page.getByLabel("Restaurant ID").fill("RAHM001");
    await page.getByLabel("Demo Access Code").fill("bad-code");
    await page.getByRole("button", { name: "Open My Restaurant Portal" }).click();
    await expect(page.getByText("Invalid restaurant portal access code.")).toBeVisible();

    // Valid login
    await page.getByLabel("Demo Access Code").fill("demo-pass");
    await page.getByRole("button", { name: "Open My Restaurant Portal" }).click();

    await expect(page.getByRole("heading", { name: "Ahm Healthy Kitchen 1" })).toBeVisible();
    await expect(page.getByText("Completed Early")).toBeVisible();
    await expect(page.getByText("Click-Attributed ROAS (24h Last Click)")).toBeVisible();
    await expect(page.getByText("3.06x")).toBeVisible();
    await expect(page.getByText("Platform-wide evidence — not your restaurant's individual causal result.")).toBeVisible();
    await expect(page.getByText("0.9973x")).toBeVisible();
    await expect(page.getByText("0.7559x–1.2745x")).toBeVisible();
    await expectVisibleCharts(page, 1);

    // Logout returns to login screen
    await page.getByRole("button", { name: "Logout" }).click();
    await expect(page.getByRole("heading", { name: "Restaurant Partner Portal" })).toBeVisible();
  });

  test("handles 403 access denied and zero-spend never-treated restaurant", async ({ page }) => {
    await page.route("**/api/v1/restaurant/portal", async (route) => {
      await route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ detail: "Access denied for another restaurant." }) });
    });

    await page.goto("/");
    await navigateToSection(page, "Restaurant Portal");
    await expect(page.getByText("Access Denied")).toBeVisible();
    await expect(page.getByText("Access denied for another restaurant.")).toBeVisible();

    // Switch to zero-spend / never-treated restaurant
    await page.unroute("**/api/v1/restaurant/portal");
    await page.route("**/api/v1/restaurant/portal", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ZERO_SPEND_PORTAL_DATA) });
    });
    await page.reload();
    await navigateToSection(page, "Restaurant Portal");
    await expect(page.getByRole("heading", { name: "Ahm Chinese Kitchen 0" })).toBeVisible();
    await expect(page.getByText("Not on Boost")).toBeVisible();
    await expect(page.getByText("No Boost campaign recorded")).toBeVisible();
  });
});
