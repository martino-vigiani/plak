/** Server finto e Vite insieme. */
import { spawn } from "node:child_process";
const env = { ...process.env, PLAK_PORT: process.env.PLAK_PORT ?? "5189" };
const kids = [spawn("node", ["mock/server.ts"], { env, stdio: "inherit" }), spawn("npx", ["vite"], { env, stdio: "inherit" })];
for (const s of ["SIGINT", "SIGTERM"] as const) process.on(s, () => { for (const k of kids) k.kill(); process.exit(); });
