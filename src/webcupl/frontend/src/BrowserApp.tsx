// SPDX-License-Identifier: BSD-2-Clause
import { useEffect, useRef, useState } from 'react';
import { zipSync, unzipSync } from 'fflate';
import App from './App';
import { BrowserProject } from './browser_storage';
import { createBrowserBackend } from './browser_backend';
import type { WorkspaceBackend } from './workspace';

type Session = { project: BrowserProject; backend: WorkspaceBackend; id: string };
export default function BrowserApp() {
  const [session, setSession] = useState<Session>();
  const [error, setError] = useState('');
  const filesInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  async function mount(project: BrowserProject) {
    const workspace = await project.describe();
    setSession({ project, backend: createBrowserBackend(project), id: workspace.root });
  }
  useEffect(() => {
    let disposed = false;
    void (async () => {
      const files = await Promise.all(
        ['counter.pld', 'counter.si'].map(async (path) => {
          const response = await fetch(new URL(`examples/${path}`, document.baseURI));
          if (!response.ok) throw new Error('The example project could not be loaded');
          return { path, data: new Uint8Array(await response.arrayBuffer()) };
        }),
      );
      const project = await BrowserProject.open({
        version: __LINCUPL_VERSION__,
        seed: { name: 'Counter', files },
      });
      if (!disposed) await mount(project);
    })().catch((error) => {
      if (!disposed) setError(String(error));
    });
    return () => {
      disposed = true;
    };
  }, []);
  if (!session)
    return (
      <div className="browser-start">
        <strong>WebCUPL</strong>
        <p>{error || 'Opening your workspace…'}</p>
        {error && <button onClick={() => location.reload()}>Try again</button>}
      </div>
    );
  const { project } = session;
  async function importSelection(selection: File[]) {
    if (!selection.length) return;
    if (
      !confirm(
        'Open another project? This replaces the saved browser copy. Download the current project first if you want to keep it.',
      )
    )
      return;
    let files = selection;
    let name: string | undefined;
    if (selection.length === 1 && /\.zip$/i.test(selection[0].name)) {
      const archive = selection[0];
      if (archive.size > 32 * 1024 * 1024) throw new Error('The archive exceeds 32 MiB');
      let size = 0,
        count = 0;
      const unpacked = unzipSync(new Uint8Array(await archive.arrayBuffer()), {
        filter: (entry) => {
          if (entry.name.endsWith('/')) return false;
          size += entry.originalSize;
          count++;
          if (entry.originalSize > 4 * 1024 * 1024 || size > 32 * 1024 * 1024 || count > 3000)
            throw new Error('The archive exceeds the project size limit');
          return true;
        },
      });
      files = Object.entries(unpacked).map(
        ([path, data]) => new File([Uint8Array.from(data)], path),
      );
      name = archive.name.replace(/\.zip$/i, '');
    }
    await project.importFiles(files, name);
    await mount(project);
  }
  async function select(folder: boolean) {
    (folder ? folderInput : filesInput).current?.click();
  }
  function selected(input: HTMLInputElement) {
    const selection = Array.from(input.files || []);
    input.value = '';
    void importSelection(selection).catch((error) => setError(String(error)));
  }
  async function downloadProject() {
    const files = await project.exportFiles();
    const contents = Object.fromEntries(files.map((file) => [file.path, file.data]));
    const url = URL.createObjectURL(
      new Blob([Uint8Array.from(zipSync(contents))], { type: 'application/zip' }),
    );
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `${(await project.describe()).name.replace(/[^\w.-]/g, '_')}.zip`;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <>
      <input
        type="file"
        multiple
        hidden
        ref={filesInput}
        aria-label="Project files or ZIP"
        onChange={(event) => selected(event.currentTarget)}
      />
      <input
        type="file"
        multiple
        hidden
        aria-label="Project folder"
        ref={(input) => {
          folderInput.current = input;
          input?.setAttribute('webkitdirectory', '');
        }}
        onChange={(event) => selected(event.currentTarget)}
      />
      {error && (
        <div className="browser-error" role="alert">
          {error}
          <button onClick={() => setError('')}>Dismiss</button>
        </div>
      )}
      <App
        key={session.id}
        backend={session.backend}
        projectActions={{
          openFiles: () => select(false),
          openFolder: () => select(true),
          download: downloadProject,
        }}
      />
    </>
  );
}
