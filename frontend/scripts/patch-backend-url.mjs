#!/usr/bin/env node
/**
 * Standalone Next.js snapshots `next.config.ts` (including rewrite destinations)
 * into `.next/standalone/server.js` and `.next/routes-manifest.json` at build
 * time. This script re-points the /api proxy to the value of BACKEND_URL when
 * the container starts, so the backend address stays a runtime environment
 * variable and the proxy itself remains a plain Next.js rewrite (no extra
 * proxy layer, no SSE buffering).
 */
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { join } from "node:path";

const BAKED_DEFAULT = "http://backend:8000";
const target = process.env.BACKEND_URL || BAKED_DEFAULT;
const root = process.cwd();

const files = [
  join(root, "server.js"),
  join(root, ".next", "routes-manifest.json"),
  join(root, ".next", "required-server-files.json"),
];

if (target === BAKED_DEFAULT) {
  console.log(`[frontend] /api proxy -> ${target} (default)`);
} else {
  let patched = 0;
  for (const file of files) {
    if (!existsSync(file)) continue;
    const contents = readFileSync(file, "utf8");
    if (!contents.includes(BAKED_DEFAULT)) continue;
    writeFileSync(file, contents.split(BAKED_DEFAULT).join(target));
    patched += 1;
  }
  console.log(`[frontend] /api proxy re-pointed to ${target} (${patched} file(s) patched)`);
}
