// SPDX-License-Identifier: BSD-2-Clause
import { parseDesign, parseDiagnostics, parseWaveform, type DeviceCatalog } from './artifacts.ts';
import type { BrowserToolProject, BrowserFile } from './browser_storage.ts';
import type { Job, WorkspaceBackend } from './workspace';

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
const generated = /\.(abs|doc|jed|lst|sim|so|wo|fit|tt2|tt3|io|pin|pla)$/i;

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
      const cwd = slash < 0 ? '' : active.source.slice(0, slash);
      const name = active.source.slice(slash + 1);
      const stem = active.source.replace(/\.pld$/i, '');
      let files = snapshot.files.filter(
        (file) => !(generated.test(file.path) && file.path.replace(/\.[^.]+$/, '') === stem),
      );
      const removePaths = snapshot.files
        .filter((file) => !files.includes(file))
        .map((file) => file.path);
      let generation = snapshot.generation;
      compiled.delete(active.source);
      for (const phase of active.action === 'simulate' ? ['compile', 'simulate'] : ['compile']) {
        if (job !== active || active.cancelled) return;
        active.phase = phase;
        const tool = phase === 'compile' ? 'cupl' : 'csim';
        const args = [phase === 'compile' ? '-jalxnm4' : '-lnw', name];
        active.output += `\n› ${tool} ${args.join(' ')}\n\n`;
        const result = await invoke(tool, args, files, library, cwd, active);
        if (job !== active || active.cancelled) return;
        active.exitCode = result.status;
        const primary = phase === 'compile' ? active.source : `${stem}.si`;
        active.diagnostics.push(
          ...parseDiagnostics(
            [...result.stdout, ...result.stderr].join('\n'),
            primary,
            decode(files, primary),
          ),
        );
        generation = await project.publish(
          result.files,
          generation,
          phase === 'compile' ? removePaths : [],
        );
        if (job !== active || active.cancelled) return;
        files = result.files;
        if (phase === 'compile' && !result.status)
          compiled.set(active.source, decode(files, active.source));
        if (phase === 'simulate' && result.files.some((file) => file.path === `${stem}.wo`))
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
    files: project,
    tools: {
      async status() {
        return { ...job, diagnostics: [...job.diagnostics] };
      },
      async run(source, action) {
        if (job.running) throw new Error('A job is already running');
        const snapshot = await project.snapshot();
        if (job.running) throw new Error('A job is already running');
        if (!/\.pld$/i.test(source) || !snapshot.files.some((file) => file.path === source))
          throw new Error('Select a CUPL source file to build');
        const active = {
          ...emptyJob(),
          id: crypto.randomUUID(),
          source,
          action,
          phase: 'compile',
          running: true,
        };
        job = active;
        void execute(active, snapshot);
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
