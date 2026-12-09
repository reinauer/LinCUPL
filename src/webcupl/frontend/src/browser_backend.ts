// SPDX-License-Identifier: BSD-2-Clause
import { parseDesign, parseDiagnostics, parseWaveform, type DeviceCatalog } from './artifacts.ts';
import type { BrowserToolProject, BrowserFile } from './browser_storage.ts';
import type { Job, WorkspaceBackend } from './workspace';
import {
  compilerArgs,
  compareArgs,
  normalizeToolOptions,
  type ToolOptions,
} from './tool_options.ts';

type Result = { status: number; stdout: string[]; stderr: string[]; files: BrowserFile[] };
const decode = (files: BrowserFile[], path: string) => {
  const data = files.find((file) => file.path === path)?.data;
  if (!data) return '';
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(data);
  } catch {
    return Array.from(data, (c) => String.fromCharCode(c)).join('');
  }
};
const emptyJob = (): Job => ({
  id: '',
  running: false,
  cancelled: false,
  phase: '',
  action: '',
  source: '',
  output: '',
  exitCode: 0,
  duration: 0,
  diagnostics: [],
  waveform: '',
});
const generated = /\.(abs|doc|jed|lst|sim|so|wo|fit|tt2|tt3|io|pin|pla|edf)$/i;
const simulationOutputs = /\.(sim|so|wo)$/i;

export function createBrowserBackend(project: BrowserToolProject): WorkspaceBackend {
  let job = emptyJob();
  let stopWorker: (() => void) | undefined;
  const compiled = new Map<string, string>();
  let assets: Promise<{ library: Uint8Array; catalog: DeviceCatalog }> | undefined;
  const assetUrl = (path: string) => new URL(path, document.baseURI);
  async function loadAssets() {
    if (!assets)
      assets = (async () => {
        const [library, catalog] = await Promise.all([
          fetch(assetUrl('wasm/lincupl.dl')),
          fetch(assetUrl('devices.json')),
        ]);
        if (!library.ok || !catalog.ok)
          throw new Error('The compiler assets could not be loaded. Reload and try again.');
        return {
          library: new Uint8Array(await library.arrayBuffer()),
          catalog: (await catalog.json()) as DeviceCatalog,
        };
      })().catch((error) => {
        assets = undefined;
        throw error;
      });
    return assets;
  }
  function invoke(
    tool: string,
    args: string[],
    files: BrowserFile[],
    library: Uint8Array,
    cwd: string,
    active: Job,
  ): Promise<Result> {
    return new Promise((resolve, reject) => {
      const worker = new Worker(assetUrl('wasm/worker.js'), { type: 'module' });
      const cleanup = () => {
        worker.terminate();
        if (stopWorker === cancel) stopWorker = undefined;
      };
      const cancel = () => {
        cleanup();
        reject(new Error('Stopped'));
      };
      stopWorker = cancel;
      worker.onerror = (event) => {
        cleanup();
        reject(
          new Error(
            event.message ||
              'The tool worker could not start. Check that the server serves JavaScript files with a JavaScript content type, then reload.',
          ),
        );
      };
      worker.onmessageerror = () => {
        cleanup();
        reject(new Error('The tool result could not be read'));
      };
      worker.onmessage = ({ data }) => {
        if (data.id !== active.id) return;
        if (data.line !== undefined) {
          if (job === active)
            active.output = (active.output + data.line + '\n').slice(0, 1024 * 1024);
          return;
        }
        cleanup();
        if (data.error) reject(new Error(data.error));
        else resolve(data.result);
      };
      worker.postMessage({ id: active.id, tool, args, files, library, cwd });
    });
  }
  async function execute(
    active: Job,
    snapshot: Awaited<ReturnType<BrowserToolProject['snapshot']>>,
    options: ToolOptions,
  ) {
    const started = performance.now();
    const deadline = setTimeout(() => {
      if (job !== active || !active.running) return;
      active.output += '\nThe job exceeded three minutes.\n';
      active.cancelled = true;
      stopWorker?.();
      active.running = false;
      active.exitCode = -1;
    }, 180000);
    try {
      const { library } = await loadAssets();
      if (job !== active || active.cancelled) return;
      const slash = active.source.lastIndexOf('/');
      const cwd = active.action === 'compare' || slash < 0 ? '' : active.source.slice(0, slash);
      const basename = active.source.slice(slash + 1);
      const name = basename.startsWith('-') ? `./${basename}` : basename;
      const stem = active.source.replace(/\.(pld|jed)$/i, '');
      const sameStem = (path: string) => path.replace(/\.[^.]+$/, '') === stem;
      const stale = active.action === 'jedec' ? simulationOutputs : generated;
      let files =
        active.action === 'compare'
          ? snapshot.files
          : snapshot.files.filter((file) => !(stale.test(file.path) && sameStem(file.path)));
      const removePaths = snapshot.files
        .filter((file) => !files.includes(file))
        .map((file) => file.path);
      let generation = snapshot.generation;
      if (active.action === 'build' || active.action === 'simulate') compiled.delete(active.source);
      const phases =
        active.action === 'compare'
          ? ['compare']
          : active.action === 'jedec'
            ? ['simulate']
            : active.action === 'simulate'
              ? ['compile', 'simulate']
              : ['compile'];
      for (const phase of phases) {
        if (job !== active || active.cancelled) return;
        active.phase = phase;
        const tool = phase === 'compile' ? 'cupl' : phase === 'compare' ? 'jedcompare' : 'csim';
        const args =
          phase === 'compile'
            ? [...compilerArgs(options.compiler), name]
            : phase === 'compare'
              ? [...compareArgs(options), '--', active.source, options.reference!]
              : [active.action === 'jedec' ? '-flnw' : '-lnw', name];
        active.output += `\n› ${tool} ${args.join(' ')}\n\n`;
        const result = await invoke(tool, args, files, library, cwd, active);
        if (job !== active || active.cancelled) return;
        active.exitCode = result.status;
        if (phase === 'compare') {
          if ((await project.snapshot()).generation !== snapshot.generation)
            throw new Error(
              'The project changed during comparison. Run it again on the saved files.',
            );
          // Equivalence is read-only, including when a limit stops the proof.
          break;
        }
        const primary = phase === 'compile' ? active.source : `${stem}.si`;
        active.diagnostics.push(
          ...parseDiagnostics(
            [...result.stdout, ...result.stderr].join('\n'),
            primary,
            decode(files, primary),
          ),
        );
        const published =
          active.action === 'jedec'
            ? [
                ...files.filter(
                  (file) => !(simulationOutputs.test(file.path) && sameStem(file.path)),
                ),
                ...result.files.filter(
                  (file) => simulationOutputs.test(file.path) && sameStem(file.path),
                ),
              ]
            : result.files;
        generation = await project.publish(
          published,
          generation,
          phase === 'compile' || active.action === 'jedec' ? removePaths : [],
        );
        if (job !== active || active.cancelled) return;
        files = published;
        if (phase === 'compile' && !result.status)
          compiled.set(active.source, decode(files, active.source));
        if (phase === 'simulate' && published.some((file) => file.path === `${stem}.wo`))
          active.waveform = `${stem}.wo`;
        if (result.status) break;
      }
    } catch (error) {
      if (job === active && !active.cancelled) {
        active.exitCode = -1;
        active.output += `\n${error instanceof Error ? error.message : String(error)}\n`;
      }
    } finally {
      clearTimeout(deadline);
      active.running = false;
      active.duration = performance.now() - started;
    }
  }
  return {
    files: {
      async describe() {
        const workspace = await project.describe();
        try {
          const { catalog } = await loadAssets();
          return { ...workspace, deviceCount: Object.keys(catalog).length };
        } catch {
          // Project files remain available if the compiler assets cannot load.
          return workspace;
        }
      },
      read: (path) => project.read(path),
      write: (path, text, revision) => project.write(path, text, revision),
      create: (path, text) => project.create(path, text),
      rename: (path, newPath, revision) => project.rename(path, newPath, revision),
    },
    tools: {
      async status() {
        return { ...job, diagnostics: [...job.diagnostics] };
      },
      async run(source, action, options = {}) {
        if (job.running) throw new Error('A job is already running');
        if (!['build', 'simulate', 'jedec', 'compare'].includes(action))
          throw new Error('Unknown tool action');
        const checked = normalizeToolOptions(options);
        const snapshot = await project.snapshot();
        if (job.running) throw new Error('A job is already running');
        const fuseInput = action === 'jedec' || action === 'compare';
        if (
          !(fuseInput ? /\.jed$/i : /\.pld$/i).test(source) ||
          !snapshot.files.some((file) => file.path === source)
        )
          throw new Error(fuseInput ? 'Select a JEDEC file' : 'Select a CUPL source file to build');
        if (
          action === 'compare' &&
          (!checked.reference ||
            !/\.jed$/i.test(checked.reference) ||
            !snapshot.files.some((file) => file.path === checked.reference))
        )
          throw new Error('Select an existing reference JEDEC file');
        if (
          (action === 'simulate' || action === 'jedec') &&
          !snapshot.files.some((file) => file.path === source.replace(/\.(pld|jed)$/i, '.si'))
        )
          throw new Error('Add a companion .si file with simulation vectors');
        const active = {
          ...emptyJob(),
          id: crypto.randomUUID(),
          source,
          action,
          phase: action === 'compare' ? 'compare' : action === 'jedec' ? 'simulate' : 'compile',
          running: true,
        };
        job = active;
        void execute(active, snapshot, checked);
        return { ...active };
      },
      async stop() {
        if (job.running) {
          job.cancelled = true;
          job.running = false;
          job.exitCode = -1;
          stopWorker?.();
        }
        return { ...job };
      },
      async design(path) {
        const [{ files }, { catalog }] = await Promise.all([project.snapshot(), loadAssets()]);
        const source = decode(files, path);
        return parseDesign(
          source,
          compiled.get(path) === source ? decode(files, path.replace(/\.pld$/i, '.sim')) : '',
          catalog,
        );
      },
      async waveform(path) {
        const { files } = await project.snapshot();
        const stem = path.replace(/\.wo$/i, '');
        return parseWaveform(path, decode(files, path), {
          source: decode(files, `${stem}.pld`),
          sim: decode(files, `${stem}.sim`),
        });
      },
    },
  };
}
