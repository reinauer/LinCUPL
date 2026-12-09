import { runTool } from "./run.mjs";

// The caller starts one worker per invocation and can cancel it with terminate().
self.onmessage = async ({ data }) => {
  self.onmessage = null;
  const { id, ...job } = data;
  try {
    const result = await runTool({
      ...job,
      onOutput: (stream, line) => self.postMessage({ id, stream, line }),
    });
    self.postMessage({ id, result });
  } catch (error) {
    self.postMessage({ id, error: String(error) });
  } finally {
    self.close();
  }
};
