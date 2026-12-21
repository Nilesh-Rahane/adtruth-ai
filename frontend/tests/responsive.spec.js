import { test, expect } from "@playwright/test";
import { attachPageMonitors, navigateToSection } from "./helpers.js";

const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900, hasDrawer: false },
  { name: "tablet", width: 768, height: 1024, hasDrawer: true },
  { name: "mobile", width: 390, height: 844, hasDrawer: true },
];

test.describe("Responsive Layout & Viewport Usability", () => {
  for (const vp of VIEWPORTS) {
    test(`renders cleanly without horizontal overflow on ${vp.name} (${vp.width}x${vp.height})`, async ({
      page,
    }) => {
      const monitor = attachPageMonitors(page);
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto("/");

      await expect(page.locator("h1").first()).toContainText("Executive Overview");

      if (vp.hasDrawer) {
        const openBtn = page.getByRole("button", { name: "Open navigation" });
        await expect(openBtn).toBeVisible();
        await openBtn.click();
        const closeBtn = page.getByRole("button", { name: "Close navigation" });
        await expect(closeBtn).toBeVisible();
        await closeBtn.click();
        await expect(closeBtn).toBeHidden();
      } else {
        await expect(page.locator("aside")).toBeVisible();
      }

      // Check document does not overflow horizontally on Overview, Incrementality, and AI Analyst
      for (const section of ["Overview", "Incrementality", "AI Analyst"]) {
        await navigateToSection(page, section);
        await expect(page.locator("h1").first()).toBeVisible();

        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth
        );
        expect(
          overflow,
          `Horizontal overflow on ${vp.name} / ${section} should be <= 1px`
        ).toBeLessThanOrEqual(1);
      }

      // Verify Analyst input remains visible & usable at this viewport
      const analystInput = page.getByPlaceholder(
        "Ask e.g. 'Are Tomato Ads actually profitable?' or 'Why did Kolkata GMV decline?'"
      );
      await expect(analystInput).toBeVisible();
      const inputBox = await analystInput.boundingBox();
      expect(inputBox).not.toBeNull();
      expect(inputBox.width).toBeGreaterThan(150);

      monitor.assertClean();
    });
  }
});
