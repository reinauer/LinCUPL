// SPDX-License-Identifier: BSD-2-Clause
// Run with playwright-cli run-code against a dedicated webcupl --demo workspace.
async function webcuplBrowserCheck(page) {
  const mac = await page.evaluate(() => navigator.platform.includes("Mac"));
  const modifier = mac ? "Meta" : "Control";
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page
    .getByRole("textbox", { name: "CUPL source editor", exact: true })
    .waitFor({ state: "attached" });
  await page.getByRole("button", { name: "Simulate", exact: true }).click();
  await page.getByText("20 vectors", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Zoom in", exact: true }).click();
  await page
    .getByRole("button", { name: "Fit all vectors", exact: true })
    .click();
  await page.getByRole("spinbutton", { name: "Inspect vector" }).fill("17");
  await page.getByRole("spinbutton", { name: "Inspect vector" }).press("Tab");
  const values = await page.locator(".signal-row").allTextContents();
  if (!values.some((s) => s.includes("count") && s.includes("F")))
    throw new Error("Bus cursor value is not F");
  await page.locator(".monaco-editor").click({ position: { x: 180, y: 80 } });
  await page.keyboard.press(mac ? "Meta+ArrowDown" : "Control+End");
  await page.keyboard.insertText("/* browser check */");
  await page.getByText("1 unsaved", { exact: true }).waitFor();
  await page.getByRole("treeitem", { name: "counter.si", exact: true }).click();
  await page.getByRole("tab", { name: "counter.pld", exact: true }).click();
  await page.locator(".monaco-editor").click({ position: { x: 180, y: 80 } });
  for (let i = 0; i < 8; i++) {
    await page.keyboard.press(`${modifier}+z`);
    if (
      (await page.locator(".save-status").textContent()) === "All changes saved"
    )
      break;
  }
  await page.getByText("All changes saved", { exact: true }).waitFor();
  await page.locator(".monaco-editor").click({ position: { x: 180, y: 80 } });
  await page.keyboard.press(mac ? "Meta+ArrowDown" : "Control+End");
  await page.keyboard.insertText("INVALID;");
  await page.getByRole("button", { name: "Build ⌘ ↵" }).click();
  await page.getByText("Needs attention", { exact: true }).waitFor();
  await page.getByRole("tab", { name: /^Problems/ }).click();
  const diagnostic = page.locator(".diagnostic").first();
  await diagnostic.waitFor();
  await diagnostic.click();
  await page.locator(".monaco-editor").click({ position: { x: 180, y: 80 } });
  for (let i = 0; i < 8; i++) {
    await page.keyboard.press(`${modifier}+z`);
    if (
      !(await page.locator(".view-line").filter({ hasText: "INVALID" }).count())
    )
      break;
  }
  await page.getByRole("button", { name: "Simulate", exact: true }).click();
  await page.getByText("20 vectors", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Toggle color theme" }).click();
  if ((await page.locator("html").getAttribute("data-theme")) !== "light")
    throw new Error("Theme failed");
  await page.screenshot({ path: "output/playwright/webcupl-light.png" });
  await page.getByRole("button", { name: "Toggle color theme" }).click();
  await page.getByRole("button", { name: "Find a file" }).click();
  await page
    .getByPlaceholder("Find a file or run a command…")
    .fill("counter.si");
  await page.getByPlaceholder("Find a file or run a command…").press("Enter");
  if (
    (await page
      .getByRole("tab", { name: "counter.si", exact: true })
      .getAttribute("aria-selected")) !== "true"
  )
    throw new Error("Quick open failed");
  await page.getByRole("tab", { name: "counter.pld", exact: true }).click();
  await page.locator(".monaco-editor").click({ position: { x: 180, y: 80 } });
  await page.keyboard.press(mac ? "Meta+ArrowUp" : "Control+Home");
  await page.screenshot({ path: "output/playwright/webcupl-dark.png" });
  return {
    checked: [
      "real simulation",
      "waveform zoom and cursor",
      "editing",
      "tab undo",
      "compiler diagnostics",
      "error navigation",
      "themes",
      "quick open",
    ],
  };
}
