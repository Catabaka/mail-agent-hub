import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// 开发时：`npm run dev` 在 5173，/api 代理到本机后端 8000（与后端 Origin 白名单一致）。
// 生产：`npm run build` 生成 dist/，由 FastAPI 同源托管，前端一律使用相对路径 /api。
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: false,
        // 后端只接受 127.0.0.1:5173 / 8000 作为 Origin，开发代理沿用浏览器发来的 Origin
      },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 800,
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
