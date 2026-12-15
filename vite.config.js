import { defineConfig } from "vite";
export default defineConfig({
  server: {
    host: "127.0.0.1",
    watch: { ignored: ["**/backend/**"] },
    fs: {
      deny: [".env", ".env.*", "*.{crt,pem}", "**/.git/**", "**/backend/**"],
    },
  },
});
