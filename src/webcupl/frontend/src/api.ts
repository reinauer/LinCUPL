// SPDX-License-Identifier: BSD-2-Clause
export interface ProjectFile {
  path: string;
  size: number;
  editable: boolean;
}
export interface Workspace {
  name: string;
  root: string;
  files: ProjectFile[];
  version: string;
  library: string;
}
export interface Buffer {
  loadVersion?: number;
  text: string;
  saved: string;
  revision: string;
  editable: boolean;
  encoding: string;
  newline: string;
}
export interface Diagnostic {
  file: string;
  line: number;
  column: number;
  severity: string;
  code: string;
  message: string;
  vector: number;
}
export interface Job {
  id: string;
  running: boolean;
  cancelled: boolean;
  phase: string;
  action: string;
  source: string;
  output: string;
  exitCode: number;
  duration: number;
  diagnostics: Diagnostic[];
  waveform: string;
}
export interface Signal {
  name: string;
  bus: boolean;
  width: number;
  output: boolean;
  values: string[];
}
export interface WaveData {
  signals: Signal[];
  count: number;
  path: string;
  errors: { vector: number; pin: string; expected: string }[];
}
export interface Design {
  package: string;
  device: string;
  known: boolean;
  pins: number;
  fuses: number;
  terms: number;
  assignments: { number: number; name: string; output: boolean; activeLow: boolean }[];
}
const supplied = new URLSearchParams(location.hash.slice(1)).get('token');
if (supplied) {
  sessionStorage.setItem('webcupl-token', supplied);
  history.replaceState(null, '', location.pathname);
}
export async function api<T>(path: string, method = 'GET', data?: unknown): Promise<T> {
  const response = await fetch(`/api/${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${sessionStorage.getItem('webcupl-token') || ''}`,
      ...(data === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
  return result;
}
export const fileQuery = (path: string) => `path=${encodeURIComponent(path)}`;
export const basename = (path: string) => path.split('/').pop() || path;
export const extension = (path: string) => path.split('.').pop()?.toLowerCase() || '';
export function remembered<T>(key: string, fallback: T): T {
  try {
    return JSON.parse(localStorage.getItem(key) || 'null') ?? fallback;
  } catch {
    return fallback;
  }
}
