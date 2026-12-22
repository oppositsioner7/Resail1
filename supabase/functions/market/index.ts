// Supabase Edge Function "market": live eBay search by text or photo.
// Deployed by .github/workflows/supabase-functions.yml, which also stores the
// eBay keys (EBAY_CLIENT_ID, EBAY_CLIENT_SECRET, optional EBAY_CAMPAIGN_ID)
// from GitHub Secrets as Supabase secrets.
import { makeHandler } from "./handler.ts";

Deno.serve(makeHandler({
  clientId: Deno.env.get("EBAY_CLIENT_ID") || "",
  secret: Deno.env.get("EBAY_CLIENT_SECRET") || "",
  campaign: Deno.env.get("EBAY_CAMPAIGN_ID") || "",
  fetch,
  log: console.log,
}));
