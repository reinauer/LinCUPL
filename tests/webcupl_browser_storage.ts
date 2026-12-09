// SPDX-License-Identifier: BSD-2-Clause
import assert from "node:assert/strict";
import test from "node:test";
import { BrowserProject } from "../src/webcupl/frontend/src/browser_storage.ts";
import type {
  BrowserFile,
  BrowserPersistence,
  StoredBrowserProject,
} from "../src/webcupl/frontend/src/browser_storage.ts";

const encode = (text: string) => new TextEncoder().encode(text);
const source: BrowserFile = {
  path: "counter.pld",
  data: encode("Name Counter;\n"),
};

class MemoryStore implements BrowserPersistence {
  record: StoredBrowserProject | null = null;
  fail = false;
  async load() {
    return structuredClone(this.record);
  }
  async save(next: StoredBrowserProject, expectedGeneration: string | null) {
    if (this.fail) throw new Error("Storage quota exceeded");
    if ((this.record?.generation ?? null) !== expectedGeneration)
      throw new Error("The browser project changed");
    this.record = structuredClone(next);
  }
}

async function open(store = new MemoryStore(), files = [source]) {
  return {
    store,
    project: await BrowserProject.open({
      version: "test-version",
      seed: { name: "Counter", files },
      persistence: store,
    }),
  };
}

function selectedFile(path: string, data: Uint8Array | string) {
  const file = new File(
    [typeof data === "string" ? data : Uint8Array.from(data)],
    path.split("/").pop()!,
  );
  Object.defineProperty(file, "webkitRelativePath", {
    value: path.includes("/") ? path : "",
  });
  return file;
}

test("saved byte content and project identity survive reopening", async () => {
  const { project, store } = await open();
  const workspace = await project.describe();
  assert.equal(workspace.version, "test-version");
  const original = await project.read("counter.pld");
  const text = original.text + "/* saved locally */\n";
  const saved = await project.write("counter.pld", text, original.revision);
  assert.notEqual(saved.revision, original.revision);
  const reopened = (await open(store)).project;
  assert.equal((await reopened.describe()).root, workspace.root);
  assert.equal((await reopened.read("counter.pld")).text, text);
  const exported = await reopened.exportFiles();
  assert.deepEqual(exported[0].data, encode(text));
  exported[0].data.fill(0);
  assert.equal((await reopened.read("counter.pld")).text, text);
});

test("creating source files persists exact UTF-8 content without overwriting inputs", async () => {
  const { project, store } = await open();
  const text = "/* λ */\r\n";
  const document = await project.create("logic/new.inc", text);
  assert.equal(document.text, text);
  assert.equal(document.encoding, "UTF-8");
  assert.equal(document.newline, "CRLF");
  assert.equal(document.editable, true);
  assert.deepEqual(
    await (await open(store)).project.read("logic/new.inc"),
    document,
  );
  const before = await project.snapshot();
  for (const path of [
    "counter.pld",
    "../escape.pld",
    "build/hidden.pld",
    "new.jed",
    "counter.pld/child.inc",
  ])
    await assert.rejects(project.create(path, "replacement"));
  assert.deepEqual(await project.snapshot(), before);
});

test("renames preserve original bytes and reject stale revisions or target collisions", async () => {
  const bytes = Uint8Array.from([0x2f, 0x2a, 0xe9, 0x80, 0x2a, 0x2f, 13, 10]);
  const { project } = await open(new MemoryStore(), [
    source,
    { path: "original.inc", data: bytes },
  ]);
  const original = await project.read("original.inc");
  const before = await project.snapshot();
  await assert.rejects(
    project.rename("original.inc", "counter.pld", original.revision),
    /exists/,
  );
  await assert.rejects(
    project.rename("original.inc", "new.inc", "old revision"),
    /changed/,
  );
  await assert.rejects(
    project.rename("original.inc", "new.jed", original.revision),
  );
  assert.deepEqual(await project.snapshot(), before);
  assert.deepEqual(
    await project.rename(
      "original.inc",
      "logic/renamed.inc",
      original.revision,
    ),
    { revision: original.revision },
  );
  await assert.rejects(project.read("original.inc"), /unavailable/);
  assert.deepEqual(await project.read("logic/renamed.inc"), original);
  assert.deepEqual(
    (await project.exportFiles()).find(
      (file) => file.path === "logic/renamed.inc",
    )!.data,
    bytes,
  );
});

test("concurrent creates and rename/save races cannot lose a source file", async () => {
  const { project, store } = await open();
  const second = (await open(store)).project;
  const created = await Promise.allSettled([
    project.create("new.inc", "first"),
    second.create("new.inc", "second"),
  ]);
  assert.equal(
    created.filter((result) => result.status === "fulfilled").length,
    1,
  );
  assert.ok(["first", "second"].includes((await project.read("new.inc")).text));
  const original = await project.read("counter.pld");
  const changed = await Promise.allSettled([
    project.rename("counter.pld", "renamed.pld", original.revision),
    second.write("counter.pld", "Name Changed;", original.revision),
  ]);
  assert.equal(
    changed.filter((result) => result.status === "fulfilled").length,
    1,
  );
  const files = await project.exportFiles();
  assert.equal(files.filter((file) => file.path.endsWith(".pld")).length, 1);
  if (changed[0].status === "fulfilled")
    assert.equal((await project.read("renamed.pld")).text, original.text);
  else assert.equal((await project.read("counter.pld")).text, "Name Changed;");
});

test("new projects and failed mutations preserve the active workspace until committed", async () => {
  const { project, store } = await open();
  const second = (await open(store)).project;
  const before = await project.snapshot();
  const workspace = await project.describe();
  const original = await project.read("counter.pld");
  store.fail = true;
  await assert.rejects(project.create("new.pld", "new"), /quota/);
  await assert.rejects(
    project.rename("counter.pld", "new.pld", original.revision),
    /quota/,
  );
  await assert.rejects(project.createProject("Fresh project"), /quota/);
  store.fail = false;
  assert.deepEqual(await project.snapshot(), before);
  assert.equal((await project.describe()).root, workspace.root);
  await assert.rejects(project.createProject(" \n "), /name/);
  await project.createProject("  Fresh project  ");
  const fresh = await project.describe();
  assert.equal(fresh.name, "Fresh project");
  assert.notEqual(fresh.root, workspace.root);
  assert.deepEqual(fresh.files, []);
  await assert.rejects(second.describe(), /changed/);
  await project.create("main.pld", "Name main;\n");
  assert.equal(
    (await (await open(store)).project.read("main.pld")).text,
    "Name main;\n",
  );
  await project.createProject("Template", [source]);
  assert.equal((await project.read("counter.pld")).text, "Name Counter;\n");
});

test("saves preserve UTF-8 BOM, Latin-1 bytes and original line endings", async () => {
  const latin = Uint8Array.from([0x2f, 0x2a, 0xe9, 0x80, 0x2a, 0x2f, 13, 10]);
  const { project } = await open(new MemoryStore(), [
    { path: "latin.inc", data: latin },
    { path: "utf8.pld", data: encode("\ufeff/* λ */\r\n") },
  ]);
  const original = await project.read("latin.inc");
  assert.equal(original.text, "/*é\u0080*/\r\n");
  assert.equal(original.encoding, "Latin-1");
  assert.equal(original.newline, "CRLF");
  await project.write(
    "latin.inc",
    original.text.replace(/\r\n/g, "\n") + "Name;\n",
    original.revision,
  );
  const data = (await project.exportFiles()).find(
    (file) => file.path === "latin.inc",
  )!.data;
  assert.deepEqual(data, Uint8Array.from([...latin, ...encode("Name;\r\n")]));
  const current = await project.read("latin.inc");
  await assert.rejects(
    project.write("latin.inc", "λ", current.revision),
    /Latin-1/,
  );
  assert.equal((await project.read("latin.inc")).revision, current.revision);
  const utf8 = await project.read("utf8.pld");
  assert.equal(utf8.encoding, "UTF-8");
  assert.equal(utf8.text, "/* λ */\r\n");
  await project.write("utf8.pld", "/* λ saved */\n", utf8.revision);
  assert.deepEqual(
    (await project.exportFiles()).find((file) => file.path === "utf8.pld")!
      .data,
    encode("\ufeff/* λ saved */\r\n"),
  );
});

test("another tab cannot overwrite an edited file or publish a stale build", async () => {
  const { project, store } = await open();
  const second = (await open(store)).project;
  const before = await second.read("counter.pld");
  const snapshot = await second.snapshot();
  await project.write("counter.pld", "Name Changed;\n", before.revision);
  await assert.rejects(
    second.write("counter.pld", "Name Stale;\n", before.revision),
    /changed/,
  );
  await assert.rejects(
    second.publish(
      [{ path: "counter.jed", data: encode("stale fuses") }],
      snapshot.generation,
    ),
    /changed/,
  );
  assert.equal((await second.read("counter.pld")).text, "Name Changed;\n");
  assert.equal((await second.describe()).files.length, 1);
});

test("generated artifacts publish atomically and remain read-only", async () => {
  const { project } = await open();
  const snapshot = await project.snapshot();
  const files = [
    ...snapshot.files,
    { path: "counter.jed", data: encode("QF5892*") },
    { path: "counter.abs", data: Uint8Array.from([0, 128, 255]) },
  ];
  await project.publish(files, snapshot.generation);
  assert.notEqual((await project.snapshot()).generation, snapshot.generation);
  assert.deepEqual(
    (await project.describe()).files.map((file) => [file.path, file.editable]),
    [
      ["counter.jed", false],
      ["counter.pld", true],
    ],
  );
  assert.equal((await project.read("counter.jed")).text, "QF5892*");
  await assert.rejects(project.write("counter.jed", "bad", ""), /read-only/);
  const current = await project.snapshot();
  await assert.rejects(
    project.publish(
      [
        { path: "counter.jed", data: encode("other fuses") },
        { path: "counter.pld", data: encode("changed source") },
      ],
      current.generation,
    ),
    /cannot replace a project input/,
  );
  assert.equal((await project.read("counter.jed")).text, "QF5892*");
  assert.equal((await project.snapshot()).generation, current.generation);
});

test("EDIF and PLA outputs remain visible and replaceable after importing a compiler archive", async () => {
  const { project } = await open(new MemoryStore(), [
    source,
    { path: "counter.edf", data: encode("old netlist") },
    { path: "counter.pla", data: encode("old logic") },
  ]);
  const before = await project.snapshot();
  await project.publish(
    [
      { path: "counter.edf", data: encode("new netlist") },
      { path: "counter.pla", data: encode("new logic") },
    ],
    before.generation,
  );
  const files = (await project.describe()).files;
  for (const path of ["counter.edf", "counter.pla"])
    assert.equal(files.find((file) => file.path === path)?.editable, false);
  assert.equal((await project.read("counter.edf")).text, "new netlist");
  assert.equal((await project.read("counter.pla")).text, "new logic");
});

test("quota errors preserve the previous save and generated results", async () => {
  const { project, store } = await open();
  const original = await project.read("counter.pld");
  const snapshot = await project.snapshot();
  store.fail = true;
  await assert.rejects(
    project.write("counter.pld", "Name Lost;", original.revision),
    /quota/,
  );
  await assert.rejects(
    project.publish(
      [{ path: "counter.jed", data: encode("fuses") }],
      snapshot.generation,
    ),
    /quota/,
  );
  assert.equal((await project.read("counter.pld")).revision, original.revision);
  assert.deepEqual((await project.snapshot()).files, snapshot.files);
});

test("failed build publication removes old artifacts atomically without removing inputs", async () => {
  const { project } = await open();
  const initial = await project.snapshot();
  await project.publish(
    [
      { path: "counter.jed", data: encode("old fuses") },
      { path: "counter.wo", data: encode("old waveforms") },
      { path: "counter.report", data: encode("first fitter report") },
    ],
    initial.generation,
  );
  const before = await project.snapshot();
  await assert.rejects(
    project.publish([], before.generation, ["counter.jed", "counter.pld"]),
    /cannot remove a project input/,
  );
  assert.deepEqual(await project.snapshot(), before);
  await project.publish(
    [{ path: "counter.report", data: encode("failed fit report") }],
    before.generation,
    ["counter.jed", "counter.wo", "counter.report"],
  );
  const failed = await project.snapshot();
  assert.deepEqual(
    failed.files.map((file) => file.path),
    ["counter.pld", "counter.report"],
  );
  assert.equal(
    new TextDecoder().decode(failed.files[1].data),
    "failed fit report",
  );
  await assert.rejects(
    project.publish([], before.generation, ["counter.report"]),
    /changed/,
  );
  assert.deepEqual(await project.snapshot(), failed);
});

test("folder import preserves relative paths and bytes with a fresh draft namespace", async () => {
  const { project, store } = await open();
  const oldTab = (await open(store)).project;
  const previous = await project.describe();
  await project.importFiles([
    selectedFile("Design/main.pld", "Name Main;\n"),
    selectedFile(
      "Design/includes/defs.inc",
      Uint8Array.from([47, 47, 233, 13, 10]),
    ),
  ]);
  const workspace = await project.describe();
  assert.equal(workspace.name, "Design");
  assert.notEqual(workspace.root, previous.root);
  assert.deepEqual(
    workspace.files.map((file) => file.path),
    ["includes/defs.inc", "main.pld"],
  );
  assert.deepEqual(
    (await project.exportFiles())[0].data,
    Uint8Array.from([47, 47, 233, 13, 10]),
  );
  await assert.rejects(oldTab.read("counter.pld"), /changed/);
});

test("invalid and duplicate paths reject the whole import without losing the project", async () => {
  const { project } = await open();
  const original = await project.snapshot();
  for (const paths of [
    ["../outside.pld"],
    ["/absolute.pld"],
    ["a\\b.pld"],
    ["hidden/.data.inc"],
    ["same.pld", "same.pld"],
    ["x", "x/y.pld"],
  ]) {
    await assert.rejects(
      project.importFiles(paths.map((path) => selectedFile(path, "Name;"))),
    );
    assert.deepEqual(await project.snapshot(), original);
  }
});

test("simultaneous saves use compare-and-swap instead of losing a change", async () => {
  const { project, store } = await open();
  const second = (await open(store)).project;
  const original = await project.read("counter.pld");
  const saves = await Promise.allSettled([
    project.write("counter.pld", "Name One;", original.revision),
    second.write("counter.pld", "Name Two;", original.revision),
  ]);
  assert.equal(
    saves.filter((result) => result.status === "fulfilled").length,
    1,
  );
  assert.equal(
    saves.filter((result) => result.status === "rejected").length,
    1,
  );
  assert.ok(
    ["Name One;", "Name Two;"].includes(
      (await project.read("counter.pld")).text,
    ),
  );
});
