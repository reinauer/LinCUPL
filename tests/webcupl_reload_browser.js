// SPDX-License-Identifier: BSD-2-Clause
// Run against a dedicated static counter workspace through Playwright CLI.
async function webcuplReloadCheck(page) {
  const mac = await page.evaluate(() => navigator.platform.includes("Mac"));
  await page.getByRole("tab", { name: "counter.pld", exact: true }).click();
  await page.locator(".monaco-editor").click({ position: { x: 180, y: 80 } });
  await page.keyboard.press(mac ? "Meta+ArrowDown" : "Control+End");
  await page.keyboard.insertText("\n/* saved before immediate reload */\n");
  await page.getByText("1 unsaved", { exact: true }).waitFor();
  // Ensure there really is an older dirty draft on disk before saving.
  const key = await page.waitForFunction(() => {
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key.startsWith("webcupl-workspace:")) continue;
      const draft = JSON.parse(localStorage.getItem(key)).drafts?.[
        "counter.pld"
      ];
      if (draft?.text.includes("saved before immediate reload")) return key;
    }
    return null;
  });
  const workspaceKey = await key.jsonValue();
  // Hold the draft debounce so only saveAll's explicit flush can clear it.
  await page.evaluate(() => {
    window.webcuplRealTimeout = window.setTimeout;
    window.setTimeout = (callback, delay, ...args) =>
      delay === 300
        ? window.webcuplRealTimeout(() => {}, 0)
        : window.webcuplRealTimeout(callback, delay, ...args);
  });
  try {
    await page.keyboard.press(mac ? "Meta+s" : "Control+s");
    await page.getByText("All changes saved", { exact: true }).waitFor();
    const drafts = await page.evaluate(
      (key) => JSON.parse(localStorage.getItem(key)).drafts,
      workspaceKey,
    );
    if (Object.keys(drafts).length)
      throw new Error("Saved revisions still have stale recovery drafts");
    await page.reload();
    await page
      .getByRole("textbox", { name: "CUPL source editor", exact: true })
      .waitFor({ state: "attached" });
    await page.getByRole("button", { name: "Simulate", exact: true }).click();
    await page.getByText("20 vectors", { exact: true }).waitFor();
    return {
      synchronousDraftFlush: true,
      reloadWithoutConflict: true,
      vectors: 20,
    };
  } finally {
    await page.evaluate(() => {
      if (window.webcuplRealTimeout)
        window.setTimeout = window.webcuplRealTimeout;
    });
  }
}
