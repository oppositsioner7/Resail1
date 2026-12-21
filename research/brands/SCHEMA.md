# Brand database schema (shared by all research files)

Each file `research/brands/<segment>.json` is a JSON array of objects:

{
  "name": "Official brand name",
  "aliases": ["other spellings / abbreviations / sub-lines, e.g. 'CDG', 'DRKSHDW'"],
  "parent": "parent brand if this is a sub-line, else ''",
  "country": "country of origin (English)",
  "city": "city or ''",
  "founded": "year or ''",
  "designer": "founder / designer or ''",
  "segment": "one of the SEGMENTS below",
  "tags": ["3-6 values from TAGS below"],
  "priceTier": "$ (<100 EUR typical item) | $$ (100-300) | $$$ (300-800) | $$$$ (800+)",
  "status": "active | defunct | hiatus | unknown",
  "archiveValue": "low | medium | high  (how sought-after older pieces are on resale)",
  "whereSold": "official-site | retailers | resale-only | drops-only | mixed",
  "website": "official domain only if confirmed, else ''",
  "instagram": "handle without @ only if confirmed, else ''",
  "fakeStoreWarning": true/false (known counterfeit 'official' shops exist),
  "confidence": "high | medium | low",
  "notes": "one short line, English"
}

SEGMENTS: japan-avant, japan-street, asia-contemporary, eu-avant, eu-luxury, eu-street,
fr-underground, us-designer, us-street, indie-insta, techwear-outdoor, sneakers-footwear,
workwear-heritage, contemporary (mass-market and contemporary: Zara, Sandro, Lacoste)

TAGS: dark, avant, luxury, punk, gothic, japan, korea, china, street, skate, y2k, rave,
minimal, tailoring, sport, techwear, outdoor, workwear, military, denim, grunge, washed,
rhinestone, basics, archive, vintage, craft, knit, leather, footwear, preppy, graphic, artisanal
