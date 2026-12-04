import { defineConfig } from "vite";
import webExtension from "vite-plugin-web-extension";
import { resolve } from "path";
import { copyFileSync, mkdirSync, existsSync } from "fs";

export default defineConfig({
  plugins: [
    webExtension({
      manifest: "manifest.json",
    }),
    // Copy icons directory into dist after build
    {
      name: "copy-icons",
      closeBundle() {
        const iconsDir = resolve(__dirname, "icons");
        const outDir = resolve(__dirname, "dist/icons");
        if (!existsSync(iconsDir)) return;
        if (!existsSync(outDir)) mkdirSync(outDir, { recursive: true });
        for (const file of ["icon16.png", "icon48.png", "icon128.png"]) {
          const src = resolve(iconsDir, file);
          if (existsSync(src)) copyFileSync(src, resolve(outDir, file));
        }
      },
    },
  ],
  build: {
    outDir: "dist",
    sourcemap: true,
  },
});
