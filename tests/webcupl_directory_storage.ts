// SPDX-License-Identifier: BSD-2-Clause
import assert from "node:assert/strict";
import test from "node:test";
import {
  DirectoryProject,
  DirectoryPermissionError,
  DirectoryCommitError,
  directoryPermission,
  requestDirectoryAccess,
  rememberDirectory,
  rememberedDirectory,
  forgetDirectory,
} from "../src/webcupl/frontend/src/directory_storage.ts";
import type {
  DirectoryHandle,
  DirectoryFileHandle,
  DirectoryWriter,
  DirectoryPersistence,
  SavedDirectory,
} from "../src/webcupl/frontend/src/directory_storage.ts";

const encode = (text: string) => new TextEncoder().encode(text);
const source = "Name part; Device g22v10; Pin 2=a; Pin 23=q; q=a;\n";
const absent = () =>
  new DOMException("The file does not exist", "NotFoundError");
type Entry = { data: Uint8Array; id: number; locked: boolean };

class Disk {
  entries = new Map<string, Entry>();
  directories = new Set([""]);
  state: PermissionState = "granted";
  requests = 0;
  opens = 0;
  commits: string[] = [];
  aborts: string[] = [];
  failWrite = new Set<string>();
  failClose = new Set<string>();
  failRemove = new Set<string>();
  onWrite?: (path: string) => void;
  onClose?: (path: string) => void;
  serial = 0;
  constructor(
    files: Record<string, string | Uint8Array> = { "part.pld": source },
  ) {
    for (const [path, data] of Object.entries(files)) this.replace(path, data);
  }
  replace(path: string, data: string | Uint8Array) {
    const parts = path.split("/");
    parts.pop();
    while (parts.length) {
      this.directories.add(parts.join("/"));
      parts.pop();
    }
    this.entries.set(path, {
      data: typeof data === "string" ? encode(data) : Uint8Array.from(data),
      id: ++this.serial,
      locked: false,
    });
  }
  text(path: string) {
    return new TextDecoder().decode(this.entries.get(path)!.data);
  }
  root() {
    return new Directory(this, "");
  }
}

class Handle implements DirectoryFileHandle {
  readonly kind = "file";
  readonly name: string;
  disk: Disk;
  path: string;
  id: number;
  constructor(disk: Disk, path: string) {
    this.disk = disk;
    this.path = path;
    this.name = path.split("/").pop()!;
    this.id = disk.entries.get(path)!.id;
  }
  entry() {
    const entry = this.disk.entries.get(this.path);
    if (!entry || entry.id !== this.id) throw absent();
    return entry;
  }
  async getFile() {
    return new File([Uint8Array.from(this.entry().data)], this.name);
  }
  async isSameEntry(other: DirectoryFileHandle) {
    return (
      other instanceof Handle &&
      this.disk === other.disk &&
      this.id === other.id
    );
  }
  async createWritable(options?: {
    keepExistingData?: boolean;
    mode?: "exclusive";
  }): Promise<DirectoryWriter> {
    assert.equal(options?.mode, "exclusive");
    const entry = this.entry();
    if (entry.locked)
      throw new DOMException("Already open", "NoModificationAllowedError");
    entry.locked = true;
    this.disk.opens++;
    let data = new Uint8Array();
    return {
      write: async (bytes) => {
        data = Uint8Array.from(bytes);
        this.disk.onWrite?.(this.path);
        if (this.disk.failWrite.has(this.path))
          throw new Error(`No space for ${this.path}`);
      },
      close: async () => {
        if (this.disk.failClose.has(this.path))
          throw new Error(`Cannot commit ${this.path}`);
        this.entry().data = data;
        entry.locked = false;
        this.disk.commits.push(this.path);
        this.disk.onClose?.(this.path);
      },
      abort: async () => {
        entry.locked = false;
        this.disk.aborts.push(this.path);
      },
    };
  }
}

class Directory implements DirectoryHandle {
  readonly kind = "directory";
  readonly name: string;
  disk: Disk;
  path: string;
  constructor(disk: Disk, path: string) {
    this.disk = disk;
    this.path = path;
    this.name = path.split("/").pop() || "Project";
  }
  child(name: string) {
    return this.path ? `${this.path}/${name}` : name;
  }
  async *values() {
    const prefix = this.path ? `${this.path}/` : "";
    for (const path of [...this.disk.directories].sort()) {
      if (
        path &&
        path.startsWith(prefix) &&
        !path.slice(prefix.length).includes("/")
      )
        yield new Directory(this.disk, path);
    }
    for (const path of [...this.disk.entries.keys()].sort()) {
      if (path.startsWith(prefix) && !path.slice(prefix.length).includes("/"))
        yield new Handle(this.disk, path);
    }
  }
  async getDirectoryHandle(name: string, options?: { create?: boolean }) {
    const path = this.child(name);
    if (this.disk.entries.has(path))
      throw new DOMException("Is a file", "TypeMismatchError");
    if (!this.disk.directories.has(path)) {
      if (!options?.create) throw absent();
      this.disk.directories.add(path);
    }
    return new Directory(this.disk, path);
  }
  async getFileHandle(name: string, options?: { create?: boolean }) {
    const path = this.child(name);
    if (this.disk.directories.has(path))
      throw new DOMException("Is a directory", "TypeMismatchError");
    if (!this.disk.entries.has(path)) {
      if (!options?.create) throw absent();
      this.disk.replace(path, new Uint8Array());
    }
    return new Handle(this.disk, path);
  }
  async removeEntry(name: string) {
    const path = this.child(name);
    if (this.disk.failRemove.has(path))
      throw new Error(`Cannot remove ${path}`);
    const entry = this.disk.entries.get(path);
    if (!entry) throw absent();
    if (entry.locked)
      throw new DOMException("Is open", "NoModificationAllowedError");
    this.disk.entries.delete(path);
  }
  async queryPermission() {
    return this.disk.state;
  }
  async requestPermission() {
    this.disk.requests++;
    this.disk.state = "granted";
    return this.disk.state;
  }
  async isSameEntry(other: DirectoryHandle) {
    return (
      other instanceof Directory &&
      this.disk === other.disk &&
      this.path === other.path
    );
  }
}

function open(disk = new Disk(), id = "test-folder") {
  return DirectoryProject.open({
    handle: disk.root(),
    version: "test-version",
    id,
  });
}

test("source creation writes a new file without replacing existing data", async () => {
  const disk = new Disk();
  const project = await open(disk);
  const text = "/* λ */\r\n";
  const document = await project.create("logic/new.inc", text);
  assert.equal(document.editable, true);
  assert.equal(document.encoding, "UTF-8");
  assert.equal(document.newline, "CRLF");
  assert.equal(disk.text("logic/new.inc"), text);
  assert.deepEqual(await project.read("logic/new.inc"), document);
  const before = await project.snapshot();
  for (const path of [
    "part.pld",
    "../escape.pld",
    "build/hidden.pld",
    "new.jed",
    "part.pld/child.inc",
  ])
    await assert.rejects(project.create(path, "replacement"));
  assert.deepEqual(await project.snapshot(), before);
  disk.failWrite.add("broken.pld");
  await assert.rejects(project.create("broken.pld", "new"), /No space/);
  assert.deepEqual(await project.snapshot(), before);
});

test("directory renames preserve byte encoding and reject stale or occupied destinations", async () => {
  const bytes = Uint8Array.from([0x2f, 0x2a, 0xe9, 0x80, 0x2a, 0x2f, 13, 10]);
  const disk = new Disk({ "part.pld": source, "original.inc": bytes });
  const project = await open(disk);
  const original = await project.read("original.inc");
  const before = await project.snapshot();
  await assert.rejects(
    project.rename("original.inc", "part.pld", original.revision),
    /exists/,
  );
  await assert.rejects(
    project.rename("original.inc", "new.inc", "stale"),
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
  assert.equal(disk.entries.has("original.inc"), false);
  assert.deepEqual(disk.entries.get("logic/renamed.inc")!.data, bytes);
  assert.deepEqual(await project.read("logic/renamed.inc"), original);
});

test("a failed directory rename retains the original and reports a completed copy", async () => {
  const disk = new Disk();
  const project = await open(disk);
  const original = await project.read("part.pld");
  disk.failWrite.add("new.pld");
  await assert.rejects(
    project.rename("part.pld", "new.pld", original.revision),
    /No space/,
  );
  assert.equal(disk.text("part.pld"), source);
  assert.equal(disk.entries.has("new.pld"), false);
  disk.failWrite.clear();
  disk.failRemove.add("part.pld");
  await assert.rejects(
    project.rename("part.pld", "new.pld", original.revision),
    (error) => {
      assert.ok(error instanceof DirectoryCommitError);
      assert.deepEqual(error.completedPaths, ["new.pld"]);
      assert.match(error.message, /Cannot remove part.pld/);
      return true;
    },
  );
  assert.equal(disk.text("part.pld"), source);
  assert.equal(disk.text("new.pld"), source);
});

test("external edits during a rename survive both staging and a committed copy", async () => {
  for (const afterClose of [false, true]) {
    const disk = new Disk();
    const project = await open(disk);
    const original = await project.read("part.pld");
    const change = (path: string) => {
      if (path === "new.pld") disk.replace("part.pld", "Name External;\n");
    };
    if (afterClose) disk.onClose = change;
    else disk.onWrite = change;
    await assert.rejects(
      project.rename("part.pld", "new.pld", original.revision),
      /changed on disk/,
    );
    assert.equal(disk.text("part.pld"), "Name External;\n");
    assert.equal(disk.entries.has("new.pld"), afterClose);
    if (afterClose) assert.equal(disk.text("new.pld"), source);
  }
});

test("concurrent folder creates and rename/save operations do not overwrite a source", async () => {
  const disk = new Disk();
  const a = await open(disk, "picker-a");
  const b = await open(disk, "picker-b");
  const created = await Promise.allSettled([
    a.create("new.inc", "first"),
    b.create("new.inc", "second"),
  ]);
  assert.equal(
    created.filter((result) => result.status === "fulfilled").length,
    1,
  );
  const original = await a.read("part.pld");
  const renamed = await Promise.allSettled([
    a.rename("part.pld", "moved.pld", original.revision),
    b.write("part.pld", "Name Changed;", original.revision),
  ]);
  assert.equal(
    renamed.filter((result) => result.status === "fulfilled").length,
    1,
  );
  assert.equal(disk.entries.has("part.pld"), false);
  assert.equal(disk.text("moved.pld"), source);
});

test("a project at its file limit can rename without treating the temporary copy as an input", async () => {
  const disk = new Disk(
    Object.fromEntries(
      Array.from({ length: 3000 }, (_, index) => [
        `file-${index}.inc`,
        "source",
      ]),
    ),
  );
  const project = await open(disk);
  const original = await project.read("file-0.inc");
  await project.rename("file-0.inc", "renamed.inc", original.revision);
  assert.equal(disk.entries.size, 3000);
  assert.equal(disk.text("renamed.inc"), "source");
  assert.equal(disk.entries.has("file-0.inc"), false);
  await assert.rejects(
    project.create("one-too-many.inc", "source"),
    /3000 files/,
  );
});

test("remembered folders reopen without requesting permission automatically", async () => {
  const disk = new Disk();
  disk.state = "prompt";
  let saved: SavedDirectory | null = null;
  const persistence: DirectoryPersistence = {
    load: async () => saved,
    save: async (value) => {
      saved = value;
    },
    clear: async () => {
      saved = null;
    },
  };
  await rememberDirectory(
    { id: "remembered", handle: disk.root() },
    persistence,
  );
  const remembered = await rememberedDirectory(persistence);
  assert.ok(remembered);
  assert.equal(await directoryPermission(remembered.handle), "prompt");
  await assert.rejects(
    DirectoryProject.open({ ...remembered, version: "test-version" }),
    DirectoryPermissionError,
  );
  assert.equal(disk.requests, 0);
  assert.equal(await requestDirectoryAccess(remembered.handle), true);
  assert.equal(disk.requests, 1);
  const project = await DirectoryProject.open({
    ...remembered,
    version: "test-version",
  });
  assert.equal((await project.describe()).root, "directory:remembered");
  disk.state = "denied";
  await assert.rejects(project.read("part.pld"), DirectoryPermissionError);
  assert.equal(disk.requests, 1);
  await forgetDirectory(persistence);
  assert.equal(await rememberedDirectory(persistence), null);
  assert.equal(disk.text("part.pld"), source);
});

test("source saves update disk bytes while preserving encoding and line endings", async () => {
  const latin = Uint8Array.from([47, 42, 233, 128, 42, 47, 13, 10]);
  const disk = new Disk({
    "part.pld": "\ufeff" + source.replace(/\n/g, "\r\n"),
    "inc/defs.inc": latin,
  });
  const project = await open(disk);
  const original = await project.read("part.pld");
  const saved = await project.write(
    "part.pld",
    source + "/* saved */\n",
    original.revision,
  );
  assert.notEqual(saved.revision, original.revision);
  assert.deepEqual(
    disk.entries.get("part.pld")!.data,
    encode("\ufeff" + (source + "/* saved */\n").replace(/\n/g, "\r\n")),
  );
  const include = await project.read("inc/defs.inc");
  assert.equal(include.encoding, "Latin-1");
  assert.equal(include.text, "/*é\u0080*/\r\n");
  await project.write(
    "inc/defs.inc",
    include.text + "Name;\n",
    include.revision,
  );
  assert.deepEqual(
    disk.entries.get("inc/defs.inc")!.data,
    Uint8Array.from([...latin, ...encode("Name;\r\n")]),
  );
  disk.replace("part.pld", "Name External;\n");
  assert.equal((await project.read("part.pld")).text, "Name External;\n");
  await assert.rejects(
    project.write("part.pld", source, saved.revision),
    /changed on disk/,
  );
  assert.equal(disk.text("part.pld"), "Name External;\n");
});

test("changed inputs or added disk files invalidate a compilation snapshot", async () => {
  const disk = new Disk({ "part.pld": source, "part.jed": "old fuses" });
  const project = await open(disk);
  const snapshot = await project.snapshot();
  disk.replace("extra.inc", "/* external include */\n");
  await assert.rejects(
    project.publish(
      [
        ...snapshot.files.filter((file) => file.path !== "part.jed"),
        { path: "part.jed", data: encode("new fuses") },
      ],
      snapshot.generation,
    ),
    /changed on disk/,
  );
  assert.equal(disk.text("part.jed"), "old fuses");
  assert.equal(disk.opens, 0);
});

test("publication protects sources and unknown existing input files", async () => {
  const disk = new Disk({
    "part.pld": source,
    "custom.table": "original data",
  });
  const project = await open(disk);
  const before = await project.snapshot();
  for (const path of ["part.pld", "custom.table", "new.pld"]) {
    await assert.rejects(
      project.publish(
        [{ path, data: encode("replacement") }],
        before.generation,
      ),
      /cannot replace a project input/,
    );
  }
  await assert.rejects(
    project.publish([], before.generation, ["part.pld"]),
    /cannot remove a project input/,
  );
  assert.deepEqual(await project.snapshot(), before);
  assert.equal(disk.opens, 0);
});

test("only unchanged outputs written by this session can be deleted", async () => {
  const disk = new Disk({
    "part.pld": source,
    "part.jed": "native fuses",
    "part.wo": "native waveforms",
  });
  const project = await open(disk);
  let current = await project.snapshot();
  let token = await project.publish(
    [
      { path: "part.jed", data: encode("browser fuses") },
      { path: "part.report", data: encode("browser report") },
    ],
    current.generation,
    ["part.jed", "part.wo"],
  );
  assert.equal(disk.text("part.jed"), "browser fuses");
  assert.equal(disk.text("part.wo"), "native waveforms");
  assert.equal((await project.snapshot()).generation, token);
  token = await project.publish([], token, [
    "part.jed",
    "part.wo",
    "part.report",
  ]);
  assert.equal(disk.entries.has("part.jed"), false);
  assert.equal(disk.entries.has("part.report"), false);
  assert.equal(disk.text("part.wo"), "native waveforms");
  await project.publish(
    [{ path: "part.wo", data: encode("browser waveforms") }],
    token,
  );
  disk.replace("part.wo", "edited externally");
  current = await project.snapshot();
  await project.publish([], current.generation, ["part.wo"]);
  assert.equal(disk.text("part.wo"), "edited externally");
});

test("staging failure leaves existing outputs intact and removes empty new files", async () => {
  const disk = new Disk({ "part.pld": source, "part.jed": "old fuses" });
  const project = await open(disk);
  const before = await project.snapshot();
  disk.failWrite.add("part.wo");
  await assert.rejects(
    project.publish(
      [
        { path: "part.jed", data: encode("new fuses") },
        { path: "part.wo", data: encode("new waveforms") },
      ],
      before.generation,
    ),
    (error) => {
      assert.ok(error instanceof DirectoryCommitError);
      assert.deepEqual(error.completedPaths, []);
      assert.match(error.message, /No space for part.wo/);
      return true;
    },
  );
  assert.deepEqual(await project.snapshot(), before);
  assert.deepEqual(disk.commits, []);
  assert.deepEqual(disk.aborts.sort(), ["part.jed", "part.wo"]);
});

test("an external save during staging is detected before closing the source writer", async () => {
  const disk = new Disk();
  const project = await open(disk);
  const document = await project.read("part.pld");
  disk.onWrite = (path) => {
    if (path === "part.pld") disk.replace(path, "Name External;\n");
  };
  await assert.rejects(
    project.write("part.pld", source + "/* browser */", document.revision),
    /changed on disk/,
  );
  assert.equal(disk.text("part.pld"), "Name External;\n");
  assert.deepEqual(disk.commits, []);
  assert.deepEqual(disk.aborts, ["part.pld"]);
});

test("a later close failure reports partial publication explicitly", async () => {
  const disk = new Disk({
    "part.pld": source,
    "part.jed": "old fuses",
    "part.wo": "old waveforms",
  });
  const project = await open(disk);
  const snapshot = await project.snapshot();
  disk.failClose.add("part.wo");
  await assert.rejects(
    project.publish(
      [
        { path: "part.jed", data: encode("new fuses") },
        { path: "part.wo", data: encode("new waveforms") },
      ],
      snapshot.generation,
    ),
    (error) => {
      assert.ok(error instanceof DirectoryCommitError);
      assert.deepEqual(error.completedPaths, ["part.jed"]);
      assert.match(error.message, /Files already updated: part.jed/);
      return true;
    },
  );
  assert.equal(disk.text("part.jed"), "new fuses");
  assert.equal(disk.text("part.wo"), "old waveforms");
  assert.equal(disk.text("part.pld"), source);
});

test("two workspaces for the same folder do not lose a concurrent save", async () => {
  const disk = new Disk();
  const a = await open(disk);
  const b = await DirectoryProject.open({
    handle: new Directory(disk, ""),
    version: "2.0",
    id: "separate-picker-id",
  });
  assert.notEqual(a.id, b.id);
  const original = await a.read("part.pld");
  const saved = await Promise.allSettled([
    a.write("part.pld", "Name A;", original.revision),
    b.write("part.pld", "Name B;", original.revision),
  ]);
  assert.equal(
    saved.filter((result) => result.status === "fulfilled").length,
    1,
  );
  assert.equal(
    saved.filter((result) => result.status === "rejected").length,
    1,
  );
  assert.ok(["Name A;", "Name B;"].includes(disk.text("part.pld")));
});

test("unsafe paths are rejected and hidden/build files are not imported", async () => {
  const disk = new Disk({
    "part.pld": source,
    ".git/config": "hidden data",
    "build/generated.txt": "build data",
    "node_modules/dependency.js": "package data",
  });
  const project = await open(disk);
  const snapshot = await project.snapshot();
  assert.deepEqual(
    snapshot.files.map((file) => file.path),
    ["part.pld"],
  );
  for (const path of [
    "../part.pld",
    "/part.pld",
    "a\\part.pld",
    ".git/config.pld",
  ]) {
    await assert.rejects(project.read(path));
    await assert.rejects(
      project.publish([{ path, data: encode("new") }], snapshot.generation),
    );
  }
  assert.equal(disk.opens, 0);
  assert.equal(disk.text(".git/config"), "hidden data");
});
