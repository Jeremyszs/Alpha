import { defineConfig } from "vite";

export default defineConfig({
  clearScreen: false,
  server: { port: 1420, strictPort: true },
  build: {
    target: "es2022",
    outDir: "dist",
    rollupOptions: { input: { overlay: "index.html", settings: "settings.html", command: "command.html", chat: "chat.html" } },
  },
});
