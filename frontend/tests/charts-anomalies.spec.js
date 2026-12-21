import { test, expect } from "@playwright/test";
import { attachPageMonitors, expectVisibleCharts, navigateToSection } from "./helpers.js";

test.describe("Charts, Anomalies & Raw vs Clean Disclosure", () => {
  test("renders Overview, Cities, Campaigns, and Anomalies charts with live API values and raw-series disclosure", async ({
    page,
    request,
  }) => {
    const monitor = attachPageMonitors(page);

    const anomRes = await request.get("/api/v1/analytics/anomalies");
    expect(anomRes.ok()).toBe(true);
    const anomJson = await anomRes.json();
    const kol = anomJson.audit_findings.kolkata_week21_app_version_anomaly;
    const upiRow = kol.v740_payment_method_failure_rates.find(
      (r) => r.payment_method.toUpperCase() === "UPI"
    );
    const w20 = kol.kolkata_weeks_19_to_23.find((r) => r.dataset_week === 20);
    const w21 = kol.kolkata_weeks_19_to_23.find((r) => r.dataset_week === 21);
    const expectedPct = Math.abs(
      ((w21.delivered_items_gmv - w20.delivered_items_gmv) / w20.delivered_items_gmv) * 100
    ).toFixed(2);

    // 1. Overview charts (6 charts)
    await page.goto("/");
    await expectVisibleCharts(page, 6);

    // 2. Campaign Analytics charts (2 charts)
    await navigateToSection(page, "Campaign Analytics");
    await expectVisibleCharts(page, 2);

    // 3. City Performance charts (2 charts)
    await navigateToSection(page, "City Performance");
    await expectVisibleCharts(page, 2);

    // 4. Anomaly Detective charts (2 charts) + Raw Orders disclosure + dynamic register
    await navigateToSection(page, "Anomaly Detective");
    await expectVisibleCharts(page, 2);

    await expect(page.getByText(`${Number(upiRow.fail_pct).toFixed(2)}%`).first()).toBeVisible();
    await expect(
      page.getByText(`${upiRow.payment_failed} / ${upiRow.total_orders} raw UPI attempts`)
    ).toBeVisible();

    await expect(page.getByText("Raw Orders · Pre-Deduplication")).toBeVisible();
    await expect(
      page.getByText(
        "This anomaly series uses raw.orders before duplicate reconciliation. Canonical GMV and Business Question 10 use clean, deduplicated delivered orders."
      )
    ).toBeVisible();
    await expect(page.getByText(`−${expectedPct}%`)).toBeVisible();

    // Dynamic Audit Findings Register titles
    const dupCount = anomJson.audit_findings.duplicate_orders.summary.duplicate_order_id_groups;
    await expect(
      page.getByText(`1. Duplicate order_id groups (${dupCount.toLocaleString("en-IN")})`)
    ).toBeVisible();
    await expect(
      page.getByText(
        `2. Missing customer_id (${anomJson.audit_findings.missing_customer_ids.summary.raw_null_customer_rows} raw)`
      )
    ).toBeVisible();
    await expect(
      page.getByText(
        `3. Legacy city aliases (${anomJson.audit_findings.legacy_city_aliases.total_raw_mismatched_rows} raw)`
      )
    ).toBeVisible();
    await expect(page.getByText("7. Kolkata Week 21 Android 7.4.0 outage")).toBeVisible();
    await expect(page.getByText("8. Duplicate click burst (1 pair: K0449858/K0449863)")).toBeVisible();

    monitor.assertClean();
  });

  test("Anomalies page handles missing optional audit fields with graceful fallbacks", async ({
    page,
  }) => {
    const monitor = attachPageMonitors(page);

    await page.route("**/api/v1/analytics/anomalies", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          validation_summary: { passed_count: 1, warn_count: 0, fail_count: 0 },
          audit_findings: {
            duplicate_orders: { summary: {}, decision: "Duplicate decision preserved." },
            missing_customer_ids: { summary: {}, decision: "Missing customer decision." },
            legacy_city_aliases: { alias_map: {}, decision: "Alias decision." },
            pre_campaign_start_clicks: { by_days_before_start: [], matching_impressions: {}, decision: "Click decision." },
            pre_campaign_start_impressions: { by_days_before_start: [], decision: "Impr decision." },
            campaign_and_city_rollout: { city_campaign_windows: [], decision: "Rollout decision." },
            kolkata_week21_app_version_anomaly: {
              v740_payment_method_failure_rates: [],
              kolkata_weeks_19_to_23: [],
              decision: "Kolkata decision.",
            },
            duplicate_click_burst: { rows: [], decision: "Burst decision." },
          },
          kolkata_causal_sensitivity: {
            cs_did_baseline_all: { inc_roas_point: 1.0, att_orders: { estimate: 2.95 } },
            cs_did_exclude_kolkata_week21: { inc_roas_point: 1.0, att_orders: { estimate: 2.97 } },
            cs_did_exclude_kolkata_entirely: { inc_roas_point: 1.03, att_orders: { estimate: 3.01 } },
          },
          caveats: [],
        }),
      });
    });

    await page.goto("/");
    await navigateToSection(page, "Anomaly Detective");

    await expect(page.getByText("Unavailable").first()).toBeVisible();
    await expect(page.getByText("Week 21 vs Week 20 delivered GMV comparison unavailable")).toBeVisible();
    await expect(page.getByText("1. Duplicate order_id groups")).toBeVisible();
    await expect(page.getByText("8. Duplicate click burst")).toBeVisible();

    monitor.assertClean();
  });
});
