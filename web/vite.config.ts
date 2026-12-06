import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

function resolveGitSha(): string {
  const fromEnv = process.env.VITE_GIT_SHA?.trim();
  if (fromEnv) return fromEnv;
  try {
    return execSync("git rev-parse HEAD", { stdio: ["ignore", "pipe", "ignore"] }).toString().trim() || "dev";
  } catch {
    return "dev";
  }
}

const gitSha = resolveGitSha();
const gitShortSha = gitSha === "dev" ? "dev" : gitSha.slice(0, 12);
const versionPayload = `${JSON.stringify({ sha: gitSha, shortSha: gitShortSha }, null, 2)}\n`;

function gitShaPlugin(): Plugin {
  return {
    name: "git-sha",
    transformIndexHtml() {
      return [{ tag: "meta", attrs: { name: "git-sha", content: gitSha }, injectTo: "head" }];
    },
    configureServer(server) {
      server.middlewares.use("/version.json", (_req, res) => {
        res.setHeader("Content-Type", "application/json");
        res.end(versionPayload);
      });
    },
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "version.json", source: versionPayload });
    },
  };
}

// Serves the Basis Universal transcoder from the installed three package at
// /basis/ in dev and emits it next to the bundle in the build, so KTX2Loader
// never fetches it from a CDN and nothing is vendored into git.
function basisTranscoderPlugin(): Plugin {
  const dir = path.resolve(import.meta.dirname, "node_modules/three/examples/jsm/libs/basis");
  const files = ["basis_transcoder.js", "basis_transcoder.wasm"];
  return {
    name: "basis-transcoder",
    configureServer(server) {
      server.middlewares.use("/basis", (req, res) => {
        const name = (req.url ?? "").replace(/^\//, "").split("?")[0];
        if (!files.includes(name)) {
          res.statusCode = 404;
          res.end();
          return;
        }
        res.setHeader("Content-Type", name.endsWith(".wasm") ? "application/wasm" : "text/javascript");
        res.end(readFileSync(path.join(dir, name)));
      });
    },
    generateBundle() {
      for (const name of files) {
        this.emitFile({ type: "asset", fileName: `basis/${name}`, source: readFileSync(path.join(dir, name)) });
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), gitShaPlugin(), basisTranscoderPlugin()],
  define: {
    __GIT_SHA__: JSON.stringify(gitSha),
    __GIT_SHORT_SHA__: JSON.stringify(gitShortSha),
  },
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": process.env.API_TARGET ?? "http://localhost:8000",
    },
  },
});
