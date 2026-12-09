// SPDX-License-Identifier: BSD-2-Clause
// Run against a dedicated static build; this replaces its browser project.
async function staticBrowserCheck(page) {
  const origin = new URL(page.url()).origin;
  const requests = [];
  const record = (request) =>
    requests.push({
      url: request.url(),
      method: request.method(),
      body: request.postData(),
    });
  page.context().on("request", record);
  // Playwright CLI owns native dialogs. The import confirmation itself can be
  // checked with dialog-accept; this repeatable data round trip uses a test stub.
  await page.evaluate(() => {
    window.webcuplTestConfirm = window.confirm;
    window.confirm = () => true;
  });
  try {
    await page.getByRole("button", { name: "Simulate", exact: true }).click();
    await page.getByText("20 vectors", { exact: true }).waitFor();
    const downloadPromise = page.waitForEvent("download");
    await page
      .getByRole("button", { name: "Download project ZIP", exact: true })
      .click();
    const download = await downloadPromise;
    const archive = "output/playwright/webcupl-project.zip";
    await download.saveAs(archive);
    if (!download.suggestedFilename().endsWith(".zip"))
      throw new Error("Project was not a ZIP download");
    await page
      .locator('input[aria-label="Project files or ZIP"]')
      .setInputFiles(archive);
    await page
      .getByRole("textbox", { name: "CUPL source editor", exact: true })
      .waitFor({ state: "attached" });
    await page.getByText("Ready", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Simulate", exact: true }).click();
    await page.getByText("20 vectors", { exact: true }).waitFor();
    // A fresh page restores real IndexedDB state, with no local service API.
    await page.reload();
    await page
      .getByRole("treeitem", { name: "counter.jed", exact: true })
      .waitFor();
    await page.getByRole("button", { name: "Simulate", exact: true }).click();
    await page.getByText("20 vectors", { exact: true }).waitFor();
    const design = await page.locator(".pin-name").allTextContents();
    await page.evaluate(() => {
      window.webcuplTestConfirm = window.confirm;
      window.confirm = () => true;
    });
    await page
      .locator('input[aria-label="Project files or ZIP"]')
      .setInputFiles([
        {
          name: "part.pld",
          mimeType: "text/plain",
          buffer: Buffer.from(
            "Name part; Device f1502plcc44;\nPin 2=a; Pin 1=clk; Pin 4=q;\nq.d=a; q.ck=clk;\n",
          ),
        },
        {
          name: "part.si",
          mimeType: "text/plain",
          buffer: Buffer.from(
            "ORDER: clk,a,q;\nVECTORS:\n00L\nC1H\nC0L\n01L\nC1H\n",
          ),
        },
      ]);
    await page.getByText("Ready", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Simulate", exact: true }).click();
    await page.getByText("5 vectors", { exact: true }).waitFor();
    await page.getByText("Complete", { exact: true }).waitFor();
    await page
      .getByRole("treeitem", { name: "part.jed", exact: true })
      .waitFor();
    // Leave the dedicated workspace on the counter project for repeat runs.
    await page
      .locator('input[aria-label="Project files or ZIP"]')
      .setInputFiles(archive);
    await page.getByText("Ready", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Simulate", exact: true }).click();
    await page.getByText("20 vectors", { exact: true }).waitFor();
    const errors = await page
      .locator(".error-banner, .browser-error")
      .allTextContents();
    if (errors.some(Boolean)) throw new Error(errors.join("\n"));
    for (const request of requests) {
      if (
        request.method !== "GET" ||
        request.body !== null ||
        new URL(request.url).origin !== origin ||
        new URL(request.url).pathname.endsWith(".mjs") ||
        new URL(request.url).pathname.includes("/api/")
      )
        throw new Error(
          `Unexpected network activity: ${request.method} ${request.url}`,
        );
    }
    return {
      checked: [
        "browser compile and simulation",
        "project ZIP download and import",
        "IndexedDB persistence after reload",
        "ATF1502 compiler/fitter/simulator UI workflow",
        "static GET-only requests",
      ],
      requests: requests.length,
      pinLabels: design,
    };
  } finally {
    page.context().off("request", record);
    await page.evaluate(() => {
      if (window.webcuplTestConfirm) {
        window.confirm = window.webcuplTestConfirm;
        delete window.webcuplTestConfirm;
      }
    });
  }
}
