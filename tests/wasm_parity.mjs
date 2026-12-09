// SPDX-License-Identifier: BSD-2-Clause
// Compare browser tool modules with the native compiler and simulator.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import {
  mkdir,
  mkdtemp,
  readFile,
  readdir,
  rm,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

assert.ok(
  process.argv.length >= 4 && process.argv.length <= 5,
  "Usage: node tests/wasm_parity.mjs native-bin-dir wasm-bin-dir [fixtures.json]",
);
const nativeBin = resolve(process.argv[2]);
const wasmBin = resolve(process.argv[3]);
const root = fileURLToPath(new URL("../", import.meta.url));
const nativeLibrary = resolve(nativeBin, "../share/lincupl/lincupl.dl");
const library = await readFile(join(wasmBin, "lincupl.dl"));
assert.ok(
  library.equals(await readFile(nativeLibrary)),
  "Native and WebAssembly builds must use the same device library",
);
const { runTool } = await import(pathToFileURL(join(wasmBin, "run.mjs")));
const epoch = 1767225600;
const temporary = await mkdtemp(join(tmpdir(), "lincupl-wasm-parity-"));
const artifacts = ["abs", "doc", "jed", "lst", "sim", "so", "wo"];
const cases = [];
const fixtures = new WeakMap();
let invocation = 0;

async function collectFiles(directory, prefix = "") {
  const files = [];
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = prefix + entry.name;
    if (entry.isDirectory()) {
      files.push(
        ...(await collectFiles(join(directory, entry.name), path + "/")),
      );
    } else if (entry.isFile()) {
      files.push({ path, data: await readFile(join(directory, entry.name)) });
    }
  }
  return files;
}

async function runNative(tool, args, files, options = {}) {
  const directory = join(temporary, String(++invocation));
  const workingDirectory = join(directory, options.cwd ?? "");
  await mkdir(workingDirectory, { recursive: true });
  for (const file of files) {
    const target = join(directory, file.path);
    await mkdir(dirname(target), { recursive: true });
    await writeFile(target, file.data);
  }
  const env = {
    ...process.env,
    LINCUPL_SHARE: dirname(nativeLibrary),
    SOURCE_DATE_EPOCH: String(epoch),
    LINCUPL_FIT150X_MODE: options.fitterMode ?? "legacy",
    TZ: "UTC",
  };
  delete env.LIBCUPL;
  delete env.FITTERDIR;
  delete env.LINCUPL_FITTERS;
  const result = spawnSync(
    join(nativeBin, tool + (process.platform === "win32" ? ".exe" : "")),
    args,
    { cwd: workingDirectory, env, encoding: "utf8", timeout: 30000 },
  );
  assert.ifError(result.error);
  assert.equal(result.signal, null, `${tool} terminated by ${result.signal}`);
  return {
    status: result.status,
    stdout: result.stdout.split(/\r?\n/),
    stderr: result.stderr.split(/\r?\n/),
    files: await collectFiles(directory),
  };
}

function output(result) {
  return [...result.stdout, ...result.stderr].join("\n");
}

function file(result, path) {
  const found = result.files.find((entry) => entry.path === path);
  assert.ok(found, `Missing output ${path}\n${output(result)}`);
  return Buffer.from(found.data);
}

function normalizeFitterTiming(bytes) {
  // report.c records measured wall time, independently of SOURCE_DATE_EPOCH.
  // Latin-1 round-tripping leaves every byte outside this exact footer intact.
  return Buffer.from(
    bytes
      .toString("latin1")
      .replace(
        /^(FIT150[248] completed in )\d+\.\d{2}( seconds)(\r?)$/gm,
        "$1<elapsed>$2$3",
      ),
    "latin1",
  );
}

function compareArtifacts(native, wasm, name, extensions = artifacts) {
  for (const extension of extensions) {
    const path = `${name}.${extension}`;
    const expected = file(native, path);
    const actual = file(wasm, path);
    const expectedBytes =
      extension === "fit" ? normalizeFitterTiming(expected) : expected;
    const actualBytes =
      extension === "fit" ? normalizeFitterTiming(actual) : actual;
    const difference = expectedBytes.findIndex(
      (value, offset) => value !== actualBytes[offset],
    );
    assert.ok(
      expectedBytes.equals(actualBytes),
      `Native/WebAssembly output differs: ${path}, byte ${difference}\n` +
        `native: ${JSON.stringify(expectedBytes.subarray(Math.max(0, difference - 60), difference + 100).toString())}\n` +
        `wasm: ${JSON.stringify(actualBytes.subarray(Math.max(0, difference - 60), difference + 100).toString())}`,
    );
    const fixture = fixtures.get(native);
    if (fixture && extension === "fit")
      fixture.expected.normalizedFitTiming = true;
    if (
      fixture &&
      !fixture.expected.files.some((entry) => entry.path === path)
    ) {
      fixture.expected.files.push({ path, data: expected.toString("base64") });
    }
  }
}

async function runPair(tool, args, files, status = 0, options = {}) {
  const native = await runNative(tool, args, files.native ?? files, options);
  const wasm = await runTool({
    tool,
    args,
    files: files.wasm ?? files,
    library,
    epoch,
    ...options,
  });
  for (const [label, result] of Object.entries({ native, wasm })) {
    assert.equal(result.status, status, `${label} ${tool}:\n${output(result)}`);
  }
  const fixture = {
    label: `${tool} ${args.join(" ")} (${cases.length + 1})`,
    tool,
    args,
    epoch,
    ...options,
    files: (files.native ?? files).map(({ path, data }) => ({
      path,
      data: Buffer.from(data).toString("base64"),
    })),
    expected: { status, files: [] },
  };
  cases.push(fixture);
  fixtures.set(native, fixture);
  return { native, wasm };
}

function inputs(pair) {
  return { native: pair.native.files, wasm: pair.wasm.files };
}

async function example(name) {
  return Promise.all(
    ["pld", "si"].map(async (extension) => ({
      path: `${name}.${extension}`,
      data: await readFile(
        join(root, "doc/help/examples", `${name}.${extension}`),
      ),
    })),
  );
}

function atfExample(part, registered, cwd = "") {
  const prefix = cwd ? `${cwd}/` : "";
  const packagePins = part === 1508 ? 84 : 44;
  const vectors = registered
    ? ["00L", "C1H", "C0L", "01L", "C1H"]
    : ["00L", "01H", "10L", "11H"];
  return {
    vectors,
    files: [
      {
        path: `${prefix}part.pld`,
        data: Buffer.from(
          `Name part; Device f${part}plcc${packagePins};\n` +
            "Pin 2=a; Pin 1=clk; Pin 4=q;\n" +
            (registered ? "q.d=a; q.ck=clk;\n" : "q=a;\n"),
        ),
      },
      {
        path: `${prefix}part.si`,
        data: Buffer.from(`ORDER: clk,a,q;\nVECTORS:\n${vectors.join("\n")}\n`),
      },
    ],
  };
}

async function atfParity() {
  const fittedArtifacts = [
    "abs",
    "doc",
    "jed",
    "lst",
    "sim",
    "fit",
    "io",
    "pin",
    "pla",
    "tt2",
    "tt3",
  ];
  let first;
  for (const fitterMode of ["legacy", "extended"]) {
    for (const part of [1502, 1504, 1508]) {
      for (const registered of [false, true]) {
        // Exercise projects opened in subdirectories without changing source names.
        const cwd =
          fitterMode === "extended" && part === 1508 && registered
            ? "nested/project"
            : "";
        const options = { fitterMode, cwd };
        const sample = atfExample(part, registered, cwd);
        const name = cwd ? `${cwd}/part` : "part";
        const compiled = await runPair(
          "cupl",
          ["-jalxnm4", "part.pld"],
          sample.files,
          0,
          options,
        );
        compareArtifacts(compiled.native, compiled.wasm, name, fittedArtifacts);
        for (const result of Object.values(compiled)) {
          assert.match(output(result), /Design fits successfully/);
          assert.match(output(result), new RegExp(`ATF${part} Fitter`));
        }
        fixtures.get(compiled.native).expected.diagnostics = [
          `ATF${part} Fitter`,
          "Design fits successfully",
        ];
        first ??= { compiled, sample, options };
        const jedFiles = Object.fromEntries(
          Object.entries(inputs(compiled)).map(([kind, files]) => [
            kind,
            files.filter((entry) => !entry.path.endsWith(".abs")),
          ]),
        );
        const simulated = await runPair(
          "csim",
          ["-flnw", "part.pld"],
          jedFiles,
          0,
          options,
        );
        compareArtifacts(simulated.native, simulated.wasm, name, ["so", "wo"]);
        const rows = file(simulated.wasm, `${name}.wo`)
          .toString()
          .split(/\r?\n/)
          .filter((line) => line.startsWith("#V "));
        assert.deepEqual(
          rows,
          sample.vectors.map(
            (vector, index) =>
              `#V ${String(index + 1).padStart(4, "0")} ${vector}`,
          ),
        );
        console.log(
          `ATF${part} ${fitterMode} ${registered ? "registered" : "combinational"}: fitter artifacts and JEDEC vectors match`,
        );
      }
    }
  }

  // A present but invalid gate library must fail inside the fitter, and that
  // exit status must return through the compiler's synchronous fitter handoff.
  const failed = await runPair(
    "cupl",
    ["-jalxnm4", "part.pld"],
    [
      ...first.sample.files,
      { path: "atmel.std", data: Buffer.from("not_a_gate_library\n") },
    ],
    1,
    first.options,
  );
  for (const result of Object.values(failed)) {
    assert.match(output(result), /\[0010ck\] Fitter could not fit design/);
    assert.ok(!result.files.some((entry) => entry.path.endsWith(".jed")));
  }
  compareArtifacts(failed.native, failed.wasm, "part", ["fit", "tt2"]);
  fixtures.get(failed.native).expected.diagnostics = [
    "[0010ck] Fitter could not fit design",
  ];
  const recovered = await runPair(
    "cupl",
    ["-jalxnm4", "part.pld"],
    first.sample.files,
    0,
    first.options,
  );
  compareArtifacts(recovered.native, recovered.wasm, "part", fittedArtifacts);
  compareArtifacts(
    first.compiled.wasm,
    recovered.wasm,
    "part",
    fittedArtifacts,
  );
}

try {
  const cmake = await readFile(join(root, "CMakeLists.txt"), "utf8");
  const version = cmake.match(/project\(lincupl\s+VERSION\s+([0-9.]+)/)?.[1];
  assert.ok(version, "Overall LinCUPL version is missing");
  for (const tool of ["cupl", "csim"]) {
    const pair = await runPair(tool, ["--version"], []);
    fixtures.get(pair.native).expected.diagnostics = [
      `LinCUPL ${version} ${tool}`,
    ];
    for (const result of Object.values(pair)) {
      assert.equal(
        result.stdout.join("\n").trim(),
        `LinCUPL ${version} ${tool}`,
      );
    }
  }

  const counterFiles = await example("counter");
  let counterCompile;
  for (const [name, vectors] of [
    ["counter", 20],
    ["gates", 4],
  ]) {
    const source = name === "counter" ? counterFiles : await example(name);
    const compiled = await runPair("cupl", ["-jalxnm4", `${name}.pld`], source);
    compareArtifacts(compiled.native, compiled.wasm, name, [
      "abs",
      "doc",
      "jed",
      "lst",
    ]);
    const simulated = await runPair(
      "csim",
      ["-lnw", `${name}.pld`],
      inputs(compiled),
    );
    compareArtifacts(simulated.native, simulated.wasm, name);
    const waveform = file(simulated.wasm, `${name}.wo`).toString();
    assert.equal((waveform.match(/^#V /gm) ?? []).length, vectors);

    if (name === "counter") {
      counterCompile = compiled;
      assert.match(file(compiled.wasm, "counter.jed").toString(), /QF5892\b/);
      for (const row of [
        "#V 0001 00101LLLLL",
        "#V 0002 C1001LLLHL",
        "#V 0003 C1001LLHLL",
        "#V 0004 C0001LLHLL",
        "#V 0017 C1001HHHHH",
        "#V 0018 C1001LLLLL",
        "#V 0019 C0011HHHHL",
        "#V 0020 00000ZZZZL",
      ]) {
        assert.ok(
          waveform.split(/\r?\n/).includes(row),
          `Missing waveform row: ${row}`,
        );
      }
      // Remove the ABS file so JEDEC mode cannot accidentally use it.
      const jedFiles = Object.fromEntries(
        Object.entries(inputs(compiled)).map(([kind, files]) => [
          kind,
          files.filter((entry) => !entry.path.endsWith(".abs")),
        ]),
      );
      const jed = await runPair("csim", ["-flnw", "counter.pld"], jedFiles);
      compareArtifacts(jed.native, jed.wasm, name, ["so", "wo"]);
      compareArtifacts(simulated.wasm, jed.wasm, name, ["so", "wo"]);
    }
    console.log(`${name}: native/WASM artifacts and ${vectors} vectors match`);
  }

  const invalid = await runPair(
    "cupl",
    ["-a", "field.pld"],
    [
      {
        path: "field.pld",
        data: Buffer.from(
          "Name P; Device g22v10;\nPin 2 = a; Pin 3 = b; Pin 23 = y;\n" +
            "Pin 5 = Field;\nField f = [Field,b];\ny = f:3;\n",
        ),
      },
    ],
    1,
  );
  for (const result of Object.values(invalid)) {
    assert.match(output(result), /\[0007ca\] invalid syntax:/);
    assert.doesNotMatch(output(result), /\[1033ca\]/);
  }
  fixtures.get(invalid.native).expected.diagnostics = [
    "[0007ca] invalid syntax:",
  ];

  const mismatchFiles = Object.fromEntries(
    Object.entries(inputs(counterCompile)).map(([kind, files]) => [
      kind,
      files.map((entry) =>
        entry.path !== "counter.si"
          ? entry
          : {
              path: entry.path,
              data: Buffer.from(
                Buffer.from(entry.data).toString().replace('"0" L', '"1" L'),
              ),
            },
      ),
    ]),
  );
  const mismatch = await runPair(
    "csim",
    ["-lnw", "counter.pld"],
    mismatchFiles,
    1,
  );
  compareArtifacts(mismatch.native, mismatch.wasm, "counter");
  for (const result of Object.values(mismatch)) {
    assert.match(output(result), /\[0019sa\] user expected \(H\) for q0/);
  }
  fixtures.get(mismatch.native).expected.diagnostics = [
    "[0019sa] user expected (H) for q0",
  ];

  // Successful jobs after both failures must not inherit earlier global state.
  const recovered = await runPair(
    "cupl",
    ["-jalxnm4", "counter.pld"],
    counterFiles,
  );
  compareArtifacts(recovered.native, recovered.wasm, "counter", [
    "abs",
    "doc",
    "jed",
    "lst",
  ]);
  compareArtifacts(counterCompile.wasm, recovered.wasm, "counter", [
    "abs",
    "doc",
    "jed",
    "lst",
  ]);
  const simulated = await runPair(
    "csim",
    ["-lnw", "counter.pld"],
    inputs(recovered),
  );
  compareArtifacts(simulated.native, simulated.wasm, "counter");
  console.log(
    "Compiler/simulator errors, return codes and subsequent jobs match",
  );
  await atfParity();
  if (process.argv[4]) {
    const destination = resolve(process.argv[4]);
    await mkdir(dirname(destination), { recursive: true });
    await writeFile(destination, JSON.stringify({ cases }, null, 2) + "\n");
  }
} finally {
  await rm(temporary, { recursive: true, force: true });
}
