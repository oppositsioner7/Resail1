// Supabase Edge Function "identify". Deployed by .github/workflows/supabase-functions.yml.
// Secrets (set by that workflow from GitHub Secrets, never in code):
//   ANTHROPIC_API_KEY  - Claude API key
//   LURK_AI_MODEL      - optional, default claude-opus-5-5
import Anthropic from "npm:@anthropic-ai/sdk@1.23.0";
import { makeHandler } from "./handler.ts";

const key = Deno.env.get("ANTHROPIC_API_KEY");
Deno.serve(makeHandler({
  claude: key ? new Anthropic({ apiKey: key }) : null,
  model: Deno.env.get("LURK_AI_MODEL") || "claude-opus-5-5",
  supabaseUrl: Deno.env.get("SUPABASE_URL")!,
  fetch,
  log: console.log,
}));
