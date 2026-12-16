import { readFile } from "node:fs/promises";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import type { Plugin } from "vite";

// vlah run --ui and vlah ui set this to one run's recording file. The page then
// follows that run from the start, and public/recording.json is never written.
const run_recording = process.env.VLAH_RECORDING;

function serve_run_recording(path: string): Plugin {
  return {
    name: "vlah-run-recording",
    configureServer(server) {
      // vlah starts this server in its own session, so it has to notice by itself that vlah is gone.
      const parent = Number(process.env.VLAH_PARENT_PID);
      if (parent) setInterval(() => { if (process.ppid !== parent) process.exit(0); else { return; } }, 2000).unref();
      else { /* Started by hand: it runs until it is stopped. */ }
      server.middlewares.use("/recording.json", (_request, response) => {
        readFile(path).then((content) => {
          response.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "no-store" });
          response.end(content);
        }, () => {
          response.writeHead(404, { "Content-Type": "text/plain", "Cache-Control": "no-store" });
          response.end("The run has not published a recording yet.");
        });
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), ...(run_recording ? [serve_run_recording(run_recording)] : [])],
  define: { __FOLLOWS_RUN__: JSON.stringify(Boolean(run_recording)) },
  server: { host: "127.0.0.1", watch: { ignored: ["**/public/recording.json", "**/public/.recording.json.tmp"] } },
  preview: { host: "127.0.0.1" },
});
