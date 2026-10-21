import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 개발 서버(5173)에서 API 요청은 FastAPI(8000)로 넘긴다. 운영에서는 FastAPI 가 빌드 결과를 함께 제공한다.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  build: { outDir: "dist", chunkSizeWarningLimit: 900 },
});
