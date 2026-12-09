# WebCUPL

WebCUPL is a browser workspace for LinCUPL. Edit projects, build designs
and inspect simulated waveforms in one interface. The native launcher
serves the interface over loopback and works on project files on disk.
The static build runs the compiler, fitter and simulator inside browser
workers and keeps project data in the browser.

## Native launcher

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
The native adapter uses the loopback service; HTTP requests and launch
tokens are confined to that adapter. The static build uses IndexedDB
project storage and WebAssembly workers through the same contracts. A
mounted workspace keeps the same backend; switching backends must recreate
the workspace so its buffers and jobs stay together.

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
ctest --test-dir build -R '^webcupl_' --output-on-failure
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

## WebAssembly tools

The `webcupl_wasm` target builds the existing `cupl`, `csim` and ATF150x
fitter C sources with Emscripten. It uses the same version, compiler phases, simulator and
generated device library as the native build. Qt and the local HTTP
service are not needed for these modules.

Install and activate Emscripten **7.0.4** using
[emsdk](https://emscripten.org/docs/getting_started/downloads.html), then
source its `emsdk_env.sh`. Python, CMake and a build tool are also needed;
Node.js runs the parity test. From the repository root:

```sh
cmake -S . -B build/native -DLINCUPL_BUILD_GUI=OFF
cmake --build build/native --target cupl csim fit1502 fit1504 fit1508 -j

emcmake cmake -S . -B build/wasm -DCMAKE_BUILD_TYPE=Release \
  -DLINCUPL_NATIVE_BIN_DIR="$PWD/build/native/bin"
cmake --build build/wasm --target webcupl_wasm -j
ctest --test-dir build/wasm --output-on-failure
```

`build/wasm/bin` contains `cupl.mjs`, `cupl.wasm`, `csim.mjs`, `csim.wasm`,
`fit150x.mjs`, `fit150x.wasm`, `lincupl.dl`, `run.mjs`, `worker.mjs`
and license notices. Keep these files together. The
Emscripten modules are factories; importing them does not run the tools.
`cmake --install build/wasm --prefix /path/to/install` installs the bundle
under `share/lincupl/wasm`.

`runTool()` in `run.mjs` accepts a tool name, CLI arguments, project files
as `{path, data}` pairs, and the library bytes. Paths are relative to the
project and data is a `Uint8Array`. An optional `epoch` sets
`SOURCE_DATE_EPOCH` for reproducible output. It returns the exit status,
stdout/stderr lines and the resulting project files. `cwd` selects a
relative project subdirectory; `fitterMode` selects `legacy` (default)
or `extended`. Each call creates a
fresh module with its own globals and memory. Files live only in its
virtual filesystem: `/project` for the project and `/library/lincupl.dl`
for device data. No host filesystem is mounted, including under Node.js.

In a browser, start `worker.mjs` as a module worker and post the same
request with an `id`. It streams `{id, stream, line}` output messages, then replies with
`{id, result}` or `{id, error}` and closes. Use a new worker for each invocation; cancel with `terminate()`.
Pass compilation outputs into the subsequent simulation request. The UI
thread stays available while the C code runs synchronously in the worker.
This uses ordinary workers and does not require shared memory or
cross-origin isolation headers. The HTTP host only serves static files;
it must serve `.mjs` as JavaScript and `.wasm` as `application/wasm`.

The native/WebAssembly regression compares `.abs`, `.doc`, `.jed`, `.lst`,
`.sim`, `.so` and `.wo` bytes with a fixed output timestamp. It covers the
GAL22V10 counter and GAL16V8 gates examples, JEDEC simulation without an
ABS file, compiler errors, simulation mismatches and successful runs after
errors. ATF1502/1504/1508 tests cover combinational and registered designs,
both fitter modes, JEDEC simulation, nested project paths and fitter
failure propagation. Fitter artifacts are compared as well; only the
explicit elapsed-seconds footer in `.fit` reports is normalized. It also checks the shared product version and library bytes.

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

The compiler finds virtual `fit1502`, `fit1504` and `fit1508` executables.
A small Emscripten-specific `runfit_spawn` hook passes the original fitter
arguments to a separate, initialized fitter module. The existing `-dev`
argument selects its device. Virtual files are copied into the fitter and
its results back into the compiler. Native process launching is unchanged.
Other external fitter programs are not provided by this browser bundle.
The parity cases do not establish coverage of every supported device or
compiler option. Browser execution has been checked in Chromium on macOS;
Safari and Firefox still need validation.

## Static browser workspace

After configuring the Emscripten build above, enable the frontend:

```sh
cmake -S . -B build/wasm -DLINCUPL_BUILD_WEB_STATIC=ON
cmake --build build/wasm --target webcupl_static -j
python3 -m http.server 8766 --bind 127.0.0.1 --directory build/wasm/site
```

Open `http://127.0.0.1:8766/`. The complete site is in `build/wasm/site`;
any ordinary static HTTP host can serve it. No compiler service, account,
project upload or server-side execution is used. Serve the directory as a
unit, including `assets`, `wasm`, `devices.json`, `examples` and notices.
The frontend needs Node.js/npm only at build time. Its version still comes
from the root LinCUPL project. The native `webcupl /path/to/project`
launcher remains available and continues to use native tool processes.

The first visit opens the counter example. Header buttons open a folder,
selected files or a ZIP, and download the complete project as a ZIP.
Picking files reads local bytes; nothing is uploaded. Opening another
project replaces the current browser copy after confirmation. Download
it first to keep a separate copy.

Save writes to IndexedDB on the current browser origin. It does not write
back to the original folder or ZIP. Browser storage can be cleared or
restricted, so download project ZIPs for durable copies. Encoding and line
endings are preserved. Each import gets a new project identity so earlier
drafts cannot attach to unrelated files with the same names. Saved input
changes in another tab prevent stale job results from being published.
A failed build removes its previous generated artifacts. Jobs run in
workers, stream their output and can be stopped; a three-minute deadline
also terminates a running job.

Device metadata is generated from the same compiled device library and
field definitions as the tools. The browser reads existing `.sim` and
`.wo` formats for pins and waveforms. Parser tests compare those results
and diagnostic locations against the native WebCUPL service.

For a dedicated counter workspace, run `tests/webcupl_browser.js` through
Playwright CLI to exercise the interface and `tests/webcupl_static_browser.js`
to check ZIP round trips, persisted files and static-only network traffic.
The latter replaces its browser project. Offline reload caching, direct
folder write-back and deployment/cache-versioning configuration remain
follow-up work. The static bundle currently requires its HTTP host to be
available when opening or reloading the page.
