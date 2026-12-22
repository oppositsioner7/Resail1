// Live resale search: the app sends a search text or a photo, we ask eBay's
// official Browse API and return real listings with direct links.
// Kept free of Deno APIs so it can be tested with plain Node.
// No sign-in needed; eBay keys stay on the server. Results are cached for
// 15 minutes and each address gets at most 40 searches a minute.

export const BAD = /\b(replica|reps?|1:1|ua|unauthori[sz]ed|inspired|dupe|fake|bootleg|not (authentic|original|genuine)|style of|look ?alike|custom made|homage)\b/i;
const API = "https://api.ebay.com";
const CSA = "11450"; // Clothing, Shoes & Accessories
const MAX_IMG = 1_500_000;
const MARKET: Record<string, string> = {
  GB: "EBAY_GB", US: "EBAY_US", CA: "EBAY_CA", AU: "EBAY_AU", FR: "EBAY_FR", IT: "EBAY_IT", ES: "EBAY_ES",
  NL: "EBAY_NL", PL: "EBAY_PL", DE: "EBAY_DE", AT: "EBAY_AT", BE: "EBAY_BE", IE: "EBAY_IE", CH: "EBAY_CH",
};
const KINDS: [string, RegExp][] = [
  ["sneaker", /\b(sneakers?|trainers?|runners?|shoes?|schuhe|air force 1|af1|dunk (low|high)|air max|jordan [1-9]|samba|gazelle|campus 00s|9060|2002r|xt-6|kayano)\b/],
  ["boot", /\bboots?(?!cut|leg)\b|\bstiefel/],
  ["hoodie", /\b(hoodie|hooded|zip.?up|sweatshirt|crewneck|crew neck|pullover)\b/],
  ["jacket", /\b(jacket|coat|parka|puffer|bomber|varsity|vest|gilet|blazer|jacke|windbreaker|fleece)\b/],
  ["pants", /\b(jeans?|denim|pants?|trousers?|cargos?|shorts?|sweatpants?|joggers?|flares?|hose)\b/],
  ["tee", /\b(tee|t-shirt|shirt|top|tank|longsleeve|long sleeve|polo|jersey|knit|sweater|thermal|cardigan)\b/],
];
export const kindOf = (t: string) => (KINDS.find(([, r]) => r.test(t.toLowerCase())) || ["other"])[0];

export type Deps = {
  clientId: string; secret: string; campaign?: string;
  fetch: typeof fetch; now?: () => number; log?: (...a: unknown[]) => void;
};

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const out = (status: number, body: unknown, extra: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { ...CORS, "Content-Type": "application/json", ...extra } });

const money = (m: any): [number, string] | null => {
  const v = Number(m?.value);
  return isFinite(v) && v > 0 ? [Math.round(v * 100) / 100, String(m.currency || "")] : null;
};

/** one eBay item summary -> the compact listing the app uses, or null */
export function compact(it: any, market: string, checked: string) {
  const n = String(it?.title || "").trim();
  if (!n || BAD.test(n)) return null;
  const pr = money(it.price);
  const u = String(it.itemAffiliateWebUrl || it.itemWebUrl || "");
  if (!pr || !u.startsWith("https://")) return null;
  let sh: number | null = null;
  for (const o of it.shippingOptions || []) {
    const v = money(o?.shippingCost) ?? (o?.shippingCost?.value === "0.0" || o?.shippingCost?.value === "0" ? [0, ""] as [number, string] : null);
    if (v) sh = sh == null ? v[0] : Math.min(sh, v[0]);
  }
  const img = it.image?.imageUrl || it.thumbnailImages?.[0]?.imageUrl || "";
  return {
    id: "ebay:" + it.itemId, b: "", n, k: kindOf(n), p: pr[0], c: pr[1], sh, co: it.condition || "", u,
    i: String(img).replace(/\/s-l\d+\./, "/s-l500."), lo: it.itemLocation?.country || "",
    ag: (it.qualifiedPrograms || []).includes("AUTHENTICITY_GUARANTEE"), sf: it.seller?.feedbackPercentage || "",
    m: market, t: checked, live: 1,
  };
}

function hashStr(s: string) {
  let h = 2166136261;
  const part = s.length > 20000 ? s.slice(0, 10000) + s.slice(-10000) + s.length : s;
  for (let i = 0; i < part.length; i++) { h ^= part.charCodeAt(i); h = Math.imul(h, 16777619); }
  return (h >>> 0).toString(36);
}

export function makeHandler(d: Deps) {
  const now = d.now ?? (() => Date.now());
  const log = d.log ?? (() => {});
  let tok: { t: string; exp: number } | null = null;
  const cache = new Map<string, { at: number; body: unknown }>();
  const hits = new Map<string, { n: number; reset: number }>();

  async function token() {
    if (tok && tok.exp > now()) return tok.t;
    const r = await d.fetch(`${API}/identity/v1/oauth2/token`, {
      method: "POST",
      headers: { Authorization: "Basic " + btoa(`${d.clientId}:${d.secret}`), "Content-Type": "application/x-www-form-urlencoded" },
      body: "grant_type=client_credentials&scope=" + encodeURIComponent("https://api.ebay.com/oauth/api_scope"),
    });
    if (!r.ok) throw Object.assign(new Error("token " + r.status), { status: r.status });
    const j: any = await r.json();
    tok = { t: j.access_token, exp: now() + (Number(j.expires_in) || 7200) * 1000 - 120_000 };
    return tok.t;
  }

  return async (req: Request): Promise<Response> => {
    if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
    if (req.method !== "POST") return out(405, { error: "method" });
    if (!d.clientId || !d.secret) return out(503, { error: "not_configured" });

    let body: any;
    try { body = await req.json(); } catch { return out(400, { error: "bad_json" }); }
    const q = typeof body?.q === "string" ? body.q.replace(/\s+/g, " ").trim().slice(0, 120) : "";
    const img = typeof body?.image === "string" ? body.image : "";
    const country = /^[A-Z]{2}$/.test(body?.country || "") ? body.country : "EE";
    if (!q && !img) return out(400, { error: "empty" });
    if (img && (img.length > MAX_IMG || !/^[A-Za-z0-9+/]+=*$/.test(img))) return out(400, { error: "bad_image" });

    const ip = (req.headers.get("x-forwarded-for") || "").split(",")[0].trim() || "anon";
    const h = hits.get(ip);
    if (!h || h.reset < now()) hits.set(ip, { n: 1, reset: now() + 60_000 });
    else if (++h.n > 40) return out(429, { error: "busy" });
    if (hits.size > 5000) hits.clear();

    const market = MARKET[country] || "EBAY_DE";
    const key = (img ? "i:" + hashStr(img) : "q:" + q.toLowerCase()) + "|" + market + "|" + country;
    const hit = cache.get(key);
    if (hit && now() - hit.at < 15 * 60_000) return out(200, hit.body, { "X-Cache": "hit" });

    let ctx = "contextualLocation=" + encodeURIComponent("country=" + country);
    if (d.campaign) ctx = `affiliateCampaignId=${d.campaign},` + ctx;
    const params = new URLSearchParams({ category_ids: CSA, limit: "60", filter: "buyingOptions:{FIXED_PRICE}" });
    if (q) params.set("q", q);
    let r: Response;
    try {
      const t = await token();
      const headers = { Authorization: `Bearer ${t}`, "X-EBAY-C-MARKETPLACE-ID": market, "X-EBAY-C-ENDUSERCTX": ctx, "Content-Type": "application/json" };
      r = img
        ? await d.fetch(`${API}/buy/browse/v1/item_summary/search_by_image?${params}`, { method: "POST", headers, body: JSON.stringify({ image: img }) })
        : await d.fetch(`${API}/buy/browse/v1/item_summary/search?${params}`, { headers });
    } catch (e: any) {
      log("ebay error", e?.status, e?.message);
      return out(502, { error: "ebay_error" });
    }
    if (r.status === 429) return out(429, { error: "busy" });
    if (!r.ok) { log("ebay status", r.status, (await r.text()).slice(0, 300)); return out(502, { error: "ebay_error" }); }
    const j: any = await r.json();
    const checked = new Date(now()).toISOString().replace(/\.\d+Z$/, "Z");
    const items = (j.itemSummaries || []).map((it: any) => compact(it, market, checked)).filter(Boolean);
    const res = { items, market, total: j.total || items.length };
    cache.set(key, { at: now(), body: res });
    if (cache.size > 500) cache.delete(cache.keys().next().value!);
    return out(200, res);
  };
}
