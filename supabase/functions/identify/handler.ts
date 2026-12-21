// "Распознать точнее": one photo in, what the item is out.
// Kept free of Deno and npm imports so it can be tested with plain Node.
//
// Flow: check the signed-in user -> take one from their daily allowance
// (ai_take in supabase/ai.sql) -> ask Claude -> return JSON.
// The photo is not stored anywhere.

export const MAX_B64 = 1_500_000; // ~1.1 MB JPEG; the app sends ~150-300 KB

export const SYSTEM = `You identify fashion items in photos for Lurk, a search app that then finds the item on authentic resale sites (eBay, Grailed, Vinted, Vestiaire...) and in stores.

Look at the main item in the photo and say what it is. Use every visible clue: logos, monograms, hardware, labels, prints, stitching, silhouette, signature design details, materials. Many items are archive pieces (1990s-2010s), Japanese or European designer pieces, collaborations, or small Instagram brands.

Rules:
- Name the brand only if the visible clues support it. If you are not sure, leave "brand" empty and list the likely options in "alternatives". A confident wrong answer is worse than "low".
- "item": the model or line name as sellers list it (e.g. "Sukey GG Canvas Tote", "Rock Clutch", "Painter Hoodie"). Empty if unknown.
- "collection" and "year": only when the design clearly points to a season or era (e.g. "FW2004", "SS 2019", "Y2K era"). Otherwise empty. Do not invent.
- "query": the best short search query for resale sites, in English, brand + model words (e.g. "Gucci Sukey tote GG canvas").
- "kind_ru", "clues": in Russian, short. Clues are what you actually see.
- Do not judge whether the item is authentic; you only identify the design.
- If the photo shows no clothing, shoes, bag or accessory, set confidence "none".`;

export const SCHEMA = {
  type: "object",
  additionalProperties: false,
  required: ["brand", "collab_with", "item", "kind_ru", "collection", "year", "confidence", "clues", "alternatives", "query"],
  properties: {
    brand: { type: "string" },
    collab_with: { type: "array", items: { type: "string" } },
    item: { type: "string" },
    kind_ru: { type: "string" },
    collection: { type: "string" },
    year: { type: "string" },
    confidence: { type: "string", enum: ["high", "medium", "low", "none"] },
    clues: { type: "array", items: { type: "string" } },
    alternatives: { type: "array", items: { type: "string" } },
    query: { type: "string" },
  },
} as const;

type Claude = { beta: { messages: { create: (body: any) => Promise<any> } } };
export type Deps = {
  claude: Claude | null;           // null when ANTHROPIC_API_KEY is not set
  model: string;
  supabaseUrl: string;
  fetch: typeof fetch;
  log?: (...a: unknown[]) => void;
};

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const out = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { ...CORS, "Content-Type": "application/json" } });

const QUOTA: Record<number, [number, string]> = {
  [-1]: [401, "signin"],
  [-2]: [429, "user_limit"],
  [-3]: [429, "day_limit"],
};

export function makeHandler(d: Deps) {
  const log = d.log ?? (() => {});
  return async (req: Request): Promise<Response> => {
    if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
    if (req.method !== "POST") return out(405, { error: "method" });
    if (!d.claude) return out(503, { error: "not_configured" });

    const auth = req.headers.get("authorization") ?? "";
    const apikey = req.headers.get("apikey") ?? "";
    if (!/^Bearer \S+$/.test(auth) || !apikey) return out(401, { error: "signin" });
    const sb = { apikey, Authorization: auth, "Content-Type": "application/json" };

    let body: any;
    try { body = await req.json(); } catch { return out(400, { error: "bad_json" }); }
    const img = typeof body?.image === "string" ? body.image : "";
    if (!img || img.length > MAX_B64 || !/^[A-Za-z0-9+/]+=*$/.test(img)) return out(400, { error: "bad_image" });

    // Who is this? (rejects the bare public key: only a signed-in user's token passes)
    const u = await d.fetch(`${d.supabaseUrl}/auth/v1/user`, { headers: sb });
    if (!u.ok) return out(401, { error: "signin" });

    // One from today's allowance (limits live in supabase/ai.sql)
    const q = await d.fetch(`${d.supabaseUrl}/rest/v1/rpc/ai_take`, { method: "POST", headers: sb, body: "{}" });
    if (!q.ok) { log("ai_take failed", q.status, await q.text()); return out(503, { error: "not_configured" }); }
    const left = Number(await q.json());
    if (left < 0) { const [s, e] = QUOTA[left] ?? [429, "day_limit"]; return out(s, { error: e }); }

    let r: any;
    try {
      r = await d.claude.beta.messages.create({
        model: d.model,
        max_tokens: 16000,
        betas: ["server-side-fallback-2026-07-01"],
        fallbacks: "default",
        output_config: { effort: "medium", format: { type: "json_schema", schema: SCHEMA } },
        system: SYSTEM,
        messages: [{
          role: "user",
          content: [
            { type: "image", source: { type: "base64", media_type: "image/jpeg", data: img } },
            { type: "text", text: "What is this item?" },
          ],
        }],
      });
    } catch (e: any) {
      log("claude error", e?.status, e?.message);
      return out(e?.status === 429 ? 429 : 502, { error: e?.status === 429 ? "busy" : "ai_error" });
    }

    if (r.stop_reason === "refusal") return out(200, { result: null, reason: "refusal" });
    const text = (r.content ?? []).filter((b: any) => b.type === "text").map((b: any) => b.text).join("");
    let result: any;
    try { result = JSON.parse(text); } catch { log("bad output", r.stop_reason); return out(502, { error: "ai_error" }); }
    log("ok", r.model, r.usage?.input_tokens, r.usage?.output_tokens);
    return out(200, { result, left });
  };
}
