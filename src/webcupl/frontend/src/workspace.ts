// SPDX-License-Identifier: BSD-2-Clause
import type { ToolAction, ToolOptions } from './tool_options';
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
  deviceCount?: number;
}
export interface ProjectDocument {
  text: string;
  revision: string;
  editable: boolean;
  encoding: string;
  newline: string;
}
export interface Buffer extends ProjectDocument {
  loadVersion?: number;
  saved: string;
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
export interface ProjectStorage {
  describe(): Promise<Workspace>;
  read(path: string): Promise<ProjectDocument>;
  write(path: string, text: string, revision: string): Promise<{ revision: string }>;
  create(path: string, text: string): Promise<ProjectDocument>;
  rename(path: string, newPath: string, revision: string): Promise<{ revision: string }>;
}
export interface ToolRunner {
  status(): Promise<Job>;
  run(source: string, action: ToolAction, options?: ToolOptions): Promise<Job>;
  stop(): Promise<Job>;
  design(path: string): Promise<Design>;
  waveform(path: string): Promise<WaveData>;
}
export interface WorkspaceBackend {
  files: ProjectStorage;
  tools: ToolRunner;
}
export const basename = (path: string) => path.split('/').pop() || path;
export const extension = (path: string) => path.split('.').pop()?.toLowerCase() || '';
export function remembered<T>(key: string, fallback: T): T {
  try {
    return JSON.parse(localStorage.getItem(key) || 'null') ?? fallback;
  } catch {
    return fallback;
  }
}
