import { defineConfig } from "vite";
export default defineConfig({
  // Client-only SPA. Lucide's two React Server Component boundaries are
  // redundant here. Preserve line numbers and leave SSR and other modules alone.
  plugins: [
    {
      name: "lucide-browser-entry",
      apply: "build",
      enforce: "pre",
      transform(code, id, options) {
        if (
          options?.ssr ||
          !/\/node_modules\/lucide-react\/dist\/esm\/(Icon|context)\.mjs$/.test(
            id.replaceAll("\\", "/"),
          )
        )
          return;
        return code.replace(/^("use strict";\r?\n)"use client";/, "$1");
      },
    },
  ],
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: "three-core", test: /three[\\/]build[\\/]three\.core\.js/ },
          ],
        },
      },
    },
  },
  preview: { host: "127.0.0.1" },
  server: {
    host: "127.0.0.1",
    watch: { ignored: ["**/backend/**"] },
    fs: {
      deny: [".env", ".env.*", "*.{crt,pem}", "**/.git/**", "**/backend/**"],
    },
  },
});
