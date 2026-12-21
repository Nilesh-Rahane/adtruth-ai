import { test, expect } from "@playwright/test";
import { attachPageMonitors, navigateToSection } from "./helpers.js";

test.describe("AI Analyst UI & Grounding Transparency (Mocked API)", () => {
  test("supports Live LLM, Deterministic Fallback, Grounding Warning, Safe Error Notice, Loading/Empty guards, and Legacy messages without calling Groq", async ({
    page,
  }) => {
    const monitor = attachPageMonitors(page);

    await page.route("**/api/v1/analyst/suggestions", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          suggestions: ["Are Tomato Ads actually profitable?"],
          tools: ["get_overview", "get_incrementality", "get_anomalies"],
          provider: "openai_compatible",
          llm_configured: true,
          llm_available: true,
          model: "mock-llm-model",
        }),
      });
    });

    let callIndex = 0;
    await page.route("**/api/v1/analyst/ask", async (route) => {
      callIndex += 1;
      const reqBody = route.request().postDataJSON();
      const q = reqBody?.question || "";

      if (q.includes("slow loading check")) {
        await new Promise((r) => setTimeout(r, 350));
      }

      if (callIndex === 1) {
        // A. Live LLM response
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            question: q,
            answer: "Headline Incremental ROAS is **0.9973x** (95% CI `[0.7559, 1.2745]`).",
            mode: "llm_tool_calling",
            llm_available: true,
            llm_notice: null,
            provider: "openai_compatible",
            model: "mock-llm-model",
            tools_used: [{ tool: "get_incrementality", arguments: {} }],
            evidence: ["get_incrementality({})"],
            kpi_cards: [{ label: "Incremental ROAS", value: "1.00x", sub: "CI [0.76x, 1.27x]" }],
            chart: null,
            grounding_audit: {
              verified: true,
              verified_ci_count: 1,
              returned_ci_pair_count: 36,
              ungrounded_ci_claims: [],
            },
            limitations: ["Self-selected Boost adoption."],
            suggested_followups: [],
          }),
        });
      }

      if (callIndex === 2) {
        // B + D. Deterministic fallback with sanitized notice (plus defensive client redaction test)
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            question: q,
            answer: "Returning verified deterministic analysis for Kolkata Week 21.",
            mode: "tool_grounded_fallback",
            llm_available: false,
            llm_notice:
              "LLM rate limit exceeded (HTTP 429). Authorization: Bearer mock_token_1234567890",
            provider: "openai_compatible",
            model: null,
            tools_used: [{ tool: "get_anomalies", arguments: {} }],
            evidence: ["get_anomalies({})"],
            kpi_cards: [],
            chart: null,
            grounding_audit: {
              verified: true,
              verified_ci_count: 2,
              returned_ci_pair_count: 11,
              ungrounded_ci_claims: [],
            },
            limitations: [],
            suggested_followups: [],
          }),
        });
      }

      if (callIndex === 3) {
        // C. Grounding Warning
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            question: q,
            answer:
              "Kolkata-excluded sensitivity ROAS is 1.0044x.\n\n> **Statistical Grounding Guardrail:** Confidence interval not available in the returned analysis.",
            mode: "llm_tool_calling",
            llm_available: true,
            llm_notice: null,
            provider: "openai_compatible",
            model: "mock-llm-model",
            tools_used: [{ tool: "get_incrementality", arguments: {} }],
            evidence: [],
            kpi_cards: [],
            chart: null,
            grounding_audit: {
              verified: false,
              verified_ci_count: 0,
              returned_ci_pair_count: 36,
              ungrounded_ci_claims: ["95% CI [0.7559, 1.2745]"],
            },
            limitations: [],
            suggested_followups: [],
          }),
        });
      }

      // E. Legacy / malformed metadata response compatibility
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          answer: "Legacy response without full metadata fields.",
          mode: null,
          grounding_audit: "malformed",
          tools_used: null,
          limitations: null,
        }),
      });
    });

    await page.goto("/");
    await navigateToSection(page, "AI Analyst");
    await expect(page.locator("h1").first()).toContainText("AI Analyst");

    // Global configured indicator distinguishes configuration from live execution
    await expect(page.getByText("LLM Configured (openai_compatible · mock-llm-model)")).toBeVisible();

    const input = page.getByPlaceholder(
      "Ask e.g. 'Are Tomato Ads actually profitable?' or 'Why did Kolkata GMV decline?'"
    );
    const askBtn = page.getByRole("button", { name: "Ask" });

    // Empty question guard
    await expect(askBtn).toBeDisabled();
    await input.fill("   ");
    await expect(askBtn).toBeDisabled();

    // A. Live LLM response + loading state check
    await input.fill("slow loading check: Are Tomato Ads profitable?");
    await expect(askBtn).toBeEnabled();
    await askBtn.click();
    await expect(page.getByText("Calling verified backend analytics tools...")).toBeVisible();

    await expect(page.getByText("AI Analyst · Live LLM").first()).toBeVisible();
    await expect(page.getByText("Grounding Verified · 1 CI checked")).toBeVisible();
    await expect(page.getByText("openai_compatible · mock-llm-model").last()).toBeVisible();
    await expect(page.getByText("get_incrementality()")).toBeVisible();

    // B + D. Deterministic fallback + safe error notice & redaction check
    await input.fill("Why did Kolkata GMV decline?");
    await input.press("Enter");

    await expect(page.getByText("Deterministic Fallback")).toBeVisible();
    await expect(page.getByText("Grounding Verified · 2 CI checked")).toBeVisible();
    await expect(page.getByText("Latest Reply: Fallback Notice")).toBeVisible();
    await expect(page.getByText(/LLM rate limit exceeded/)).toBeVisible();
    const pageText = await page.locator("body").innerText();
    expect(pageText).not.toContain("mock_token_1234567890");
    // Ensure fallback card did not fabricate a model chip
    const fallbackCard = page.locator("div.bg-slate-50.border", {
      hasText: "Returning verified deterministic analysis for Kolkata Week 21.",
    });
    await expect(fallbackCard.getByText("mock-llm-model")).toHaveCount(0);

    // C. Grounding Warning
    await input.fill("What is Kolkata-excluded sensitivity ROAS?");
    await askBtn.click();
    await expect(page.getByText("Grounding Warning · 1 unverified CI")).toBeVisible();
    await expect(page.getByText("Latest Reply: Grounding Warning")).toBeVisible();

    // E. Legacy / malformed metadata message renders cleanly without throwing or inventing badges
    await input.fill("Legacy check");
    await askBtn.click();
    await expect(page.getByText("Legacy response without full metadata fields.")).toBeVisible();

    monitor.assertClean();
  });

  test("unconfigured LLM mode renders code-formatted env guidance without literal backticks", async ({
    page,
  }) => {
    const monitor = attachPageMonitors(page);

    await page.route("**/api/v1/analyst/suggestions", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          suggestions: ["Are Tomato Ads actually profitable?"],
          tools: ["get_overview"],
          provider: "openai_compatible",
          llm_configured: false,
          llm_available: false,
          model: null,
        }),
      });
    });

    await page.goto("/");
    await navigateToSection(page, "AI Analyst");

    await expect(page.getByText("Tool-Grounded Mode (No LLM Key)")).toBeVisible();
    const banner = page.locator("div.bg-blue-50", { hasText: "ADTRUTH_LLM_API_KEY" });
    await expect(banner).toBeVisible();
    await expect(banner.locator("code", { hasText: "ADTRUTH_LLM_API_KEY" }).first()).toBeVisible();
    await expect(banner.locator("code", { hasText: "backend/.env" })).toBeVisible();
    expect(await banner.innerText()).not.toContain("`");

    monitor.assertClean();
  });
});
