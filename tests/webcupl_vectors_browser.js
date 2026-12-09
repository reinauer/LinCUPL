// SPDX-License-Identifier: BSD-2-Clause
// Run through Playwright CLI against a dedicated fresh counter workspace.
async function webcuplVectorEditorCheck(page) {
  const mac = await page.evaluate(() => navigator.platform.includes("Mac"));
  async function storedVectors() {
    return page.evaluate(async () => {
      const database = await new Promise((resolve, reject) => {
        const request = indexedDB.open("lincupl-webcupl", 1);
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
      try {
        const project = await new Promise((resolve, reject) => {
          const transaction = database.transaction("projects", "readonly");
          const request = transaction.objectStore("projects").get("active");
          transaction.oncomplete = () => resolve(request.result);
          transaction.onabort = () => reject(transaction.error);
        });
        const file = project.files.find((file) => file.path === "counter.si");
        return new TextDecoder().decode(file.data);
      } finally {
        database.close();
      }
    });
  }
  const original = await storedVectors();
  const expected = original.replace('\n0 0 1 0 1  "0" L', '\n0 1 1 0 1  "0" L');
  if (expected === original)
    throw new Error("Use the unmodified counter demo for this check");
  await page.getByRole("treeitem", { name: "counter.si", exact: true }).click();
  await page.getByRole("button", { name: "Vector grid", exact: true }).click();
  await page.getByRole("region", { name: "Graphical test vectors" }).waitFor();
  if ((await page.locator(".vector-table tbody tr").count()) !== 9)
    throw new Error(
      "Repeat rows were expanded or the counter field was not resolved",
    );
  const bus = page.getByRole("textbox", {
    name: "Vector 1, count, 4 bits",
    exact: true,
  });
  await bus.fill('"GG"');
  await bus.press("Enter");
  await page.getByRole("alert").filter({ hasText: "base-16" }).waitFor();
  if ((await bus.inputValue()) !== '"0"')
    throw new Error("Invalid bus input changed the source");
  const enable = page.getByRole("textbox", {
    name: "Vector 1, en",
    exact: true,
  });
  await enable.fill("1");
  // Save directly from an uncommitted grid input: this must flush its draft.
  await enable.press(mac ? "Meta+s" : "Control+s");
  await page.getByText("All changes saved", { exact: true }).waitFor();
  if ((await storedVectors()) !== expected)
    throw new Error(
      "The grid edit changed formatting, comments, or failed to save",
    );
  await page.getByRole("button", { name: "Add vector", exact: true }).click();
  if ((await page.locator(".vector-table tbody tr").count()) !== 10)
    throw new Error("Add vector did not append one physical row");
  await page
    .getByRole("button", { name: "Move vector up", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Move vector down", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Delete vector", exact: true })
    .click();
  await page.getByRole("button", { name: "Simulate", exact: true }).click();
  await page.getByText("20 vectors", { exact: true }).waitFor();
  await page.getByText("Complete", { exact: true }).waitFor();
  if ((await storedVectors()) !== expected)
    throw new Error(
      "Adding, moving, and deleting a row disturbed existing source",
    );
  await page.reload();
  await page.getByRole("region", { name: "Graphical test vectors" }).waitFor();
  const restored = page.getByRole("textbox", {
    name: "Vector 1, en",
    exact: true,
  });
  if ((await restored.inputValue()) !== "1")
    throw new Error("Grid edit did not survive reload");
  await restored.fill("0");
  await restored.press(mac ? "Meta+s" : "Control+s");
  await page.getByText("All changes saved", { exact: true }).waitFor();
  if ((await storedVectors()) !== original)
    throw new Error("Counter fixture did not restore exactly");
  return {
    cells: true,
    invalidValues: true,
    rowOperations: true,
    shortcutSave: true,
    sourcePreservation: true,
    simulationVectors: 20,
    reload: true,
  };
}
