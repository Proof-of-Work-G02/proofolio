import path from "node:path";
import { expect, test } from "@playwright/test";

const SAMPLE_CV_PATH = path.resolve(import.meta.dirname, "fixtures", "sample-cv.pdf");

test.describe("Proofolio end-to-end journey", () => {
  test("walks from mock login through CV upload, job progress, preview, and publish to live URL", async ({
    page,
  }) => {
    await page.goto("/?mock=unauthenticated,job-progress");

    await expect(page).toHaveURL(/\/login/);
    await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();

    await page.getByRole("button", { name: "Continue with demo account" }).click();

    // FE-34: sign-in lands on My sites; the mocked list holds one published site.
    await expect(page).toHaveURL(/\/sites$/);
    await expect(page.getByRole("heading", { level: 1, name: "My sites" })).toBeVisible();
    await page.getByRole("link", { name: "Create another site" }).click();

    await expect(page).toHaveURL(/\/new$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Create your website" }),
    ).toBeVisible();

    await page.getByLabel("Your CV").setInputFiles(SAMPLE_CV_PATH);
    await page.getByLabel("GitHub (optional)").fill("alex-popescu-dev");
    await page.getByRole("button", { name: "Next: choose a design" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Choose your design" })).toBeVisible();
    await page.locator("label", { hasText: "Classic" }).click();
    await expect(page.getByRole("radio", { name: "Classic" })).toBeChecked();
    await page.getByRole("button", { name: "Build my site" }).click();

    await expect(page).toHaveURL(/\/jobs\/job-456$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Building your website" }),
    ).toBeVisible();

    await expect(
      page.getByText(
        /Waiting to start|Reading your sources|Combining what we found|Generating your website/,
      ),
    ).toBeVisible();
    await expect(page.getByText("Combining what we found…")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("Generating your website…")).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText("Your preview is ready.")).toBeVisible({ timeout: 10_000 });

    await page.getByRole("link", { name: "Open preview" }).click();

    await expect(page).toHaveURL(/\/websites\/website-456\/preview$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Preview your website" }),
    ).toBeVisible();

    const frame = page.locator('iframe[title="Website preview"]');
    await expect(frame).toBeVisible();
    await expect(frame).toHaveAttribute("sandbox", "");

    await page.getByRole("button", { name: "Publish", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();

    await dialog.getByLabel("Site address").fill("alex-e2e");
    await expect(dialog.getByText("alex-e2e.ourdomain.com")).toBeVisible();
    await dialog.getByRole("button", { name: /^Publish$/ }).click();

    await expect(dialog.getByText("Publishing...")).toBeVisible();
    await expect(dialog.getByRole("link", { name: "https://alex-e2e.ourdomain.com" })).toBeVisible({
      timeout: 15_000,
    });
    await expect(dialog.getByRole("button", { name: "Copy" })).toBeVisible();

    await dialog.getByRole("button", { name: "Done" }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByRole("link", { name: "https://alex-e2e.ourdomain.com" })).toBeVisible();
  });

  test("handles 409 SLUG_TAKEN and succeeds when publishing with another slug", async ({
    page,
  }) => {
    await page.goto("/websites/website-456/preview?mock=unauthenticated,slug-taken-once");

    await expect(page).toHaveURL(/\/login/);
    await page.getByRole("button", { name: "Continue with demo account" }).click();

    await expect(page).toHaveURL(/\/websites\/website-456\/preview/);
    await expect(page.locator('iframe[title="Website preview"]')).toBeVisible();

    await page.getByRole("button", { name: "Publish", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();

    const slugInput = dialog.getByLabel("Site address");
    await slugInput.fill("taken-slug");
    await dialog.getByRole("button", { name: /^Publish$/ }).click();

    await expect(dialog.getByText("Address already taken. Try another one.")).toBeVisible();
    await expect(slugInput).toHaveAttribute("aria-invalid", "true");

    await slugInput.fill("alex-available");
    await dialog.getByRole("button", { name: /^Publish$/ }).click();

    await expect(dialog.getByText("Publishing...")).toBeVisible();
    await expect(
      dialog.getByRole("link", { name: "https://alex-available.ourdomain.com" }),
    ).toBeVisible({ timeout: 15_000 });
  });

  test("shows failure message and Start over on a permanent job failure", async ({ page }) => {
    await page.goto("/?mock=unauthenticated,job-failed-permanent");

    await expect(page).toHaveURL(/\/login/);
    await page.getByRole("button", { name: "Continue with demo account" }).click();

    await expect(page).toHaveURL(/\/sites$/);
    await page.getByRole("link", { name: "Create another site" }).click();
    await expect(page).toHaveURL(/\/new$/);
    await page.getByLabel("Your CV").setInputFiles(SAMPLE_CV_PATH);
    await page.getByRole("button", { name: "Next: choose a design" }).click();
    await page.locator("label", { hasText: "Minimal" }).click();
    await expect(page.getByRole("radio", { name: "Minimal" })).toBeChecked();
    await page.getByRole("button", { name: "Build my site" }).click();

    await expect(page).toHaveURL(/\/jobs\/job-456$/);
    await expect(page.getByText("We couldn't build your website.")).toBeVisible();

    const alert = page.getByRole("alert");
    await expect(alert).toContainText("We couldn't read your CV.");
    await expect(alert).toContainText("Please start over");
    await expect(page.getByRole("button", { name: "Retry" })).toHaveCount(0);

    await page.getByRole("link", { name: "Start over" }).click();
    await expect(page).toHaveURL(/\/new$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Create your website" }),
    ).toBeVisible();
  });
});
