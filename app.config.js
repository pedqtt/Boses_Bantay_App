const fs = require("node:fs");
const path = require("node:path");

function parseEnv(text) {
  const values = {};
  for (const line of text.split(/\r?\n/)) {
    const match = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$/);
    if (!match) continue;
    let value = match[2].trim();
    if ((value.startsWith("'") && value.endsWith("'")) || (value.startsWith('"') && value.endsWith('"'))) value = value.slice(1, -1);
    values[match[1]] = value.replace(/\\n/g, "\n");
  }
  return values;
}

const sharedPath = process.env.BOSES_BANTAY_ENV_FILE || path.resolve(__dirname, "..", ".env");
let shared = {};
try { shared = parseEnv(fs.readFileSync(sharedPath, "utf8")); } catch { /* EAS/runtime env may supply values instead. */ }
const publicConfig = {
  EXPO_PUBLIC_SUPABASE_URL: shared.BB_SUPABASE_URL,
  EXPO_PUBLIC_SUPABASE_ANON_KEY: shared.BB_SUPABASE_ANON_KEY,
  EXPO_PUBLIC_RAG_API_URL: shared.BB_MOBILE_API_URL,
  EXPO_PUBLIC_RAG_API_KEY: shared.BB_MOBILE_API_KEY,
  EXPO_PUBLIC_WHISPER_API_URL: shared.BB_WHISPER_API_URL,
  EXPO_PUBLIC_WHISPER_API_KEY: shared.BB_WHISPER_API_KEY,
};
for (const [name, value] of Object.entries(publicConfig)) {
  if (value && !process.env[name]) process.env[name] = value;
}
module.exports = require("./app.json");
