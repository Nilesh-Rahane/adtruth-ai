import { test, expect } from "@playwright/test";
import { attachPageMonitors, expectVisibleCharts, navigateToSection } from "./helpers.js";

test.describe("Incrementality Page Diagnostics & Charts", () => {
  test("renders headline iROAS, 95% CI, pre-trend diagnostics, PSM/IPW, Kolkata sensitivity, and charts from API", async ({
    page,
    request,
  }) => {
    const monitor = attachPageMonitors(page);

    const incRes = await request.get("/api/v1/analytics/incrementality");
    expect(incRes.ok()).toBe(true);
    const inc = await incRes.json();

    const hi = inc.headline_incrementality;
    const ptOrd = inc.primary_orders.pre_trend_test;
    const ptGmv = inc.primary_gmv.pre_trend_test;
    const pd = inc.propensity_diagnostics;
    const rob = inc.robustness_checks;

    await page.goto("/");
    await navigateToSection(page, "Incrementality");
    await expect(page.locator("h1").first()).toContainText("Causal Incrementality (Staggered DiD)");

    // Event study + City iROAS + Wave + Kolkata sensitivity (4 charts)
    await expectVisibleCharts(page, 4);

    // Headline iROAS + 95% CI
    await expect(page.getByText(`${hi.incremental_roas.estimate.toFixed(2)}x`).first()).toBeVisible();
    await expect(
      page.getByText(
        `CI [${hi.incremental_roas.ci_95_low.toFixed(2)}x, ${hi.incremental_roas.ci_95_high.toFixed(2)}x]`
      )
    ).toBeVisible();

    // Pre-trend diagnostics
    await expect(
      page.getByText(
        `Pre-trends PASS (Orders p=${ptOrd.p_value.toFixed(3)}, GMV p=${ptGmv.p_value.toFixed(3)})`
      )
    ).toBeVisible();

    // PSM & IPW diagnostics from API
    await expect(
      page.getByText(`CS-DiD 1:1 PSM matched (${pd.psm_matched_unique_restaurants} rest.)`)
    ).toBeVisible();
    await expect(
      page.getByText(`p=${rob.cs_did_ipw_orders_pretrend.p_value.toFixed(4)}`)
    ).toBeVisible();
    await expect(
      page.getByText(`(${rob.cs_did_ipw_inc_roas.estimate.toFixed(2)}x)`)
    ).toBeVisible();
    await expect(
      page.getByText(`ESS to ${pd.ipw_control_effective_sample_size}`)
    ).toBeVisible();

    // Selection diagnostics counts
    await expect(
      page.getByRole("columnheader", { name: `Treated (${inc.selection_diagnostics.n_treated})` })
    ).toBeVisible();
    await expect(
      page.getByRole("columnheader", { name: `Control (${inc.selection_diagnostics.n_control})` })
    ).toBeVisible();

    // Kolkata sensitivity chart & point-only estimates do not fabricate CIs in Robustness Matrix
    await expect(page.getByText("Kolkata v7.4.0 Sensitivity")).toBeVisible();
    const psmRow = page.locator("tr", { hasText: `PSM matched (${pd.psm_matched_unique_restaurants} rest.)` });
    await expect(psmRow).toContainText(`${rob.cs_did_psm_matched_inc_roas_point.toFixed(2)}x`);
    await expect(psmRow).not.toContainText("CI [");

    monitor.assertClean();
  });
});
