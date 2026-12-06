import { execSync } from "node:child_process";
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

export default defineConfig({
  plugins: [react(), tailwindcss(), gitShaPlugin()],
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
