import createCompiler from "./cupl.mjs";
import createSimulator from "./csim.mjs";

const factories = { cupl: createCompiler, csim: createSimulator };

function projectPath(path) {
  if (
    typeof path !== "string" ||
    !path ||
    path.split("/").some((part) => !part || part === "." || part === "..") ||
    /[\\\0]/.test(path)
  ) {
    throw new Error(`Invalid project path: ${path}`);
  }
  return `/project/${path}`;
}

// A CLI invocation gets fresh globals, memory and files, just like a process.
// Nothing is mounted from the host filesystem, including when run under Node.
export async function runTool({ tool, args, files, library, epoch }) {
  if (!Object.hasOwn(factories, tool)) throw new Error(`Unknown tool: ${tool}`);
  if (epoch !== undefined && (!Number.isSafeInteger(epoch) || epoch < 0)) {
    throw new Error("The output timestamp must be a nonnegative integer");
  }
  const inputs = files.map((file) => ({
    ...file,
    fullPath: projectPath(file.path),
  }));
  const stdout = [];
  const stderr = [];
  let exitStatus;
  const module = await factories[tool]({
    thisProgram: tool,
    print: (line) => stdout.push(line),
    printErr: (line) => stderr.push(line),
    stdin: () => null,
    onExit: (status) => {
      exitStatus = status;
    },
    preRun: [
      ({ FS, ENV }) => {
        FS.mkdir("/library");
        FS.writeFile("/library/lincupl.dl", library);
        FS.mkdir("/project");
        for (const file of inputs) {
          FS.mkdirTree(file.fullPath.slice(0, file.fullPath.lastIndexOf("/")));
          FS.writeFile(file.fullPath, file.data);
        }
        FS.chdir("/project");
        ENV.LINCUPL_SHARE = "/library";
        ENV.PATH = "";
        if (epoch !== undefined) ENV.SOURCE_DATE_EPOCH = String(epoch);
      },
    ],
  });
  const { FS } = module;
  // Emscripten's Node exit handler changes process.exitCode even when callMain
  // catches the exit. Return the status to our caller without exiting its host.
  const nodeProcess = globalThis.process?.versions?.node
    ? globalThis.process
    : null;
  const hostStatus = nodeProcess?.exitCode;
  let returnedStatus;
  try {
    returnedStatus = module.callMain([...args]);
  } finally {
    if (nodeProcess) nodeProcess.exitCode = hostStatus;
  }
  const status = exitStatus ?? returnedStatus;
  if (!Number.isInteger(status))
    throw new Error("The tool did not return an exit status");
  const output = [];
  function collect(directory) {
    for (const name of FS.readdir(directory).sort()) {
      if (name === "." || name === "..") continue;
      const path = `${directory}/${name}`;
      const mode = FS.stat(path).mode;
      if (FS.isDir(mode)) collect(path);
      else if (FS.isFile(mode)) {
        output.push({
          path: path.slice("/project/".length),
          data: FS.readFile(path),
        });
      }
    }
  }
  collect("/project");
  return { status, stdout, stderr, files: output };
}
