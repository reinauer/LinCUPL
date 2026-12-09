# WebCUPL

WebCUPL is an optional browser workspace for the native LinCUPL tools. It
runs on the local machine and serves its bundled interface over loopback.
The browser does not need an Internet connection. Edit existing projects,
build designs and inspect simulated waveforms in one workspace.

## Build and run

Building requires Qt 6 Core, Network and Gui, Node.js 22.12 or newer, npm,
and the normal LinCUPL build dependencies. Qt Gui supplies the color type
used by LinSIM's shared waveform document; the service uses QCoreApplication
and does not open a Qt window. Frontend dependencies are pinned in the
npm lockfile. Node.js is only used during the build.

```sh
cmake -S . -B build -DLINCUPL_BUILD_WEB=ON
cmake --build build --target webcupl -j
build/bin/webcupl /path/to/project
```

On macOS, add `-DCMAKE_PREFIX_PATH=/opt/homebrew/opt/qt` if Qt is not
already discoverable. The default build leaves WebCUPL disabled.

`webcupl --demo` creates an editable counter example under the system
temporary directory. It prints the directory and launch URL and opens the
browser. `--no-browser` only prints the URL. `--port` selects a fixed port;
`--tools` and `--library` override the sibling executables and installed
library. A demo directory is not removed on shutdown, but the operating
system may clean temporary files later.

The frontend is embedded in the executable. Installation also needs the
usual Qt shared libraries, `cupl`, `csim`, the device library, and any
external fitter required by a selected device.

## Workspace behavior

- Open `.pld`, `.si`, `.inc` and `.dev` source files in Monaco. Generated
  text artifacts are read-only. Each open file keeps its own undo history.
- Build saves edited buffers and invokes `cupl -jalxnm4`. Simulate builds
  first, then invokes `csim -lnw` on success. The active `.pld` tab selects
  the build target; opening its vectors or artifacts keeps that target.
- Diagnostics use the desktop application's parser. Clicking a diagnostic
  opens its source location. Compiler output remains available separately.
- Waveforms use LinSIM's `SimDocument`, including bus values and mismatch
  records. The viewer supports zoom, scrolling and a vector cursor. The
  horizontal scale is vector steps, not propagation timing.
- Device attributes come from the installed library. Pin assignments come
  from the compiled design. The diagram is a logical pin map, not a
  physical package drawing.
- Save checks the file's content revision before an atomic replacement.
  An external edit produces a conflict without discarding the browser's
  changes. Reload is explicit and asks before discarding unsaved edits.
  Existing Latin-1 encoding and LF/CRLF line endings are preserved.
- Unsaved buffers, open tabs and layout are stored in the browser. Draft
  recovery is best effort: browser storage can be disabled, cleared or
  exhausted. Save writes the actual project files.

The server binds only to IPv4 loopback. API requests require the random
launch token and a matching Host/Origin. Open the full printed URL in each
new browser tab. Source files are limited to 4 MiB; hidden files, symlinks
and paths outside the project are not offered. The selected project is
trusted compiler input, not an execution sandbox. Jobs have a three-minute
limit. Stop terminates the immediate compiler or simulator process; a
separately launched external fitter may require manual termination.

WebCUPL does not implement project creation, file creation or
renaming, graphical vector editing, JEDEC simulation mode, equivalence
controls or all desktop compiler options. Edit vectors in the `.si` tab.
The desktop applications and command-line tools remain available for the
other operations.

## Development and validation

The interface uses separate `ProjectStorage` and `ToolRunner` contracts.
The local adapter implements them with the existing loopback service;
HTTP requests and launch-token handling are confined to that adapter.
Browser storage and WebAssembly workers can supply the same contracts
without changing the editor or waveform viewer. The WebAssembly compiler
and simulator can be built and tested independently as described below;
the workspace still uses the native adapter. A mounted workspace keeps the
same backend; switching backends must recreate the workspace so its buffers
and jobs stay together.

WebCUPL uses the overall LinCUPL version from the top-level CMake project.
The frontend build reads that same value and reports a mismatch if it
connects to a local service from a different LinCUPL version. There is no
separate frontend product version.

The native service is in `src/webcupl/server.cpp`; the React/TypeScript
frontend is in `src/webcupl/frontend`. CMake runs `npm ci`, type-checks and
bundles the frontend, and embeds it with Qt's resource compiler. React,
Monaco, icons and fonts are bundled locally, with third-party notices at
`/licenses.txt`. Our source files use the repository's BSD-2-Clause license.

```sh
ctest --test-dir build -R '^webcupl_(api|backend)$' --output-on-failure
```

The integration test uses a temporary workspace and real compiler and
simulator processes. It checks API access boundaries, save conflicts,
encoding, generated files, waveform bus values and diagnostic locations.
The frontend adapter test also uses real project files and native tools,
checking reconnects, version mismatches, save conflicts and result data.
Browser validation should additionally exercise editing and undo across
tabs, save and recovery, error navigation, panel resizing, both themes,
waveform scrolling and zoom, and keyboard access. macOS/Chromium is the
initial development platform; other browsers and operating systems need
separate validation.

`tests/webcupl_browser.js` exercises the editor, tab undo, real diagnostics,
waveform controls, themes and quick-open through Playwright CLI. Run it
only against a dedicated `webcupl --demo` workspace: it deliberately
introduces and then removes a compiler error. Open the printed URL in a
named Playwright session, create `output/playwright`, and run:

```sh
playwright-cli -s=webcupl run-code --filename tests/webcupl_browser.js
```

## WebAssembly compiler and simulator

The `webcupl_wasm` target builds the existing `cupl` and `csim` C sources
with Emscripten. It uses the same version, compiler phases, simulator and
generated device library as the native build. Qt and the local HTTP
service are not needed for these modules.

Install and activate Emscripten **7.0.4** using
[emsdk](https://emscripten.org/docs/getting_started/downloads.html), then
source its `emsdk_env.sh`. Python, CMake and a build tool are also needed;
Node.js runs the parity test. From the repository root:

```sh
cmake -S . -B build/native -DLINCUPL_BUILD_GUI=OFF
cmake --build build/native --target cupl csim -j

emcmake cmake -S . -B build/wasm -DCMAKE_BUILD_TYPE=Release \
  -DLINCUPL_NATIVE_BIN_DIR="$PWD/build/native/bin"
cmake --build build/wasm --target webcupl_wasm -j
ctest --test-dir build/wasm --output-on-failure
```

`build/wasm/bin` contains `cupl.mjs`, `cupl.wasm`, `csim.mjs`, `csim.wasm`,
`lincupl.dl`, `run.mjs` and `worker.mjs`. Keep these files together. The
Emscripten modules are factories; importing them does not run the tools.
`cmake --install build/wasm --prefix /path/to/install` installs the bundle
under `share/lincupl/wasm`.

`runTool()` in `run.mjs` accepts a tool name, CLI arguments, project files
as `{path, data}` pairs, and the library bytes. Paths are relative to the
project and data is a `Uint8Array`. An optional `epoch` sets
`SOURCE_DATE_EPOCH` for reproducible output. It returns the exit status,
stdout/stderr lines and the resulting project files. Each call creates a
fresh module with its own globals and memory. Files live only in its
virtual filesystem: `/project` for the project and `/library/lincupl.dl`
for device data. No host filesystem is mounted, including under Node.js.

In a browser, start `worker.mjs` as a module worker and post the same
request with an `id`. It replies with `{id, result}` or `{id, error}` and
closes. Use a new worker for each invocation; cancel with `terminate()`.
Pass compilation outputs into the subsequent simulation request. The UI
thread stays available while the C code runs synchronously in the worker.
This uses ordinary workers and does not require shared memory or
cross-origin isolation headers. The HTTP host only serves static files;
it must serve `.mjs` as JavaScript and `.wasm` as `application/wasm`.

The native/WebAssembly regression compares `.abs`, `.doc`, `.jed`, `.lst`,
`.sim`, `.so` and `.wo` bytes with a fixed output timestamp. It covers the
GAL22V10 counter and GAL16V8 gates examples, JEDEC simulation without an
ABS file, compiler errors, simulation mismatches and successful runs after
errors. It also checks the shared product version and library bytes.

To repeat the comparisons in a real browser worker, generate the native
reference fixture and serve the build directory:

```sh
node tests/wasm_parity.mjs build/native/bin build/wasm/bin build/wasm/parity.json
python3 -m http.server 8766 --bind 127.0.0.1 --directory build/wasm
```

In another terminal, using Playwright CLI:

```sh
playwright-cli -s=lincupl-wasm open http://127.0.0.1:8766/
playwright-cli -s=lincupl-wasm run-code --filename tests/wasm_browser.js
playwright-cli -s=lincupl-wasm close
```

The browser test compares the same native artifacts and checks that the
page remains responsive and requests only static files from its own host.
Generated fixtures stay in the build directory and are not distributed.

This is the engine build, not the complete static WebCUPL application.
External fitters, including the ATF150x fitter, are not connected to the
browser compiler yet. Browser project storage, output parsing and the
workspace adapter are still needed. The initial parity cases do not
establish coverage of every supported device or compiler option. Browser
execution has been checked in Chromium on macOS; Safari and Firefox still
need validation.
