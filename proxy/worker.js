// Price Fetcher Agent — optional hosted proxy (Cloudflare Worker).
//
// Purpose: end users never create/paste API keys. Muhammad hosts
// this ONCE on his free Cloudflare account; his Exa / OpenRouter
// keys live ONLY as Worker secrets (EXA_API_KEY / OPENROUTER_API_KEY
// set in the Cloudflare dashboard) — never in this file, the app,
// or the repo. The app only knows the public workers.dev URL.
//
// Endpoints:
//   GET  /health  -> {ok, service, search, chat} (booleans only)
//   POST /search  -> forwards to Exa, returns {results:[...]}
//   POST /chat    -> forwards to OpenRouter, FREE models only
//
// Abuse protection: per-IP daily caps (search 60/day, chat 30/day)
// via KV binding RATE_KV when present, else in-memory best-effort;
// request-size + query-length caps; CORS for localhost origins
// only; generic errors; keys never in responses or logs.
//
// Deploy: see proxy/README.md. Do not paste real keys into this file.

const SEARCH_DAILY_CAP = 60;
const CHAT_DAILY_CAP = 30;
const MAX_SEARCH_BODY = 16_384;
const MAX_CHAT_BODY = 262_144;
const MAX_QUERY_CHARS = 300;
const MAX_DOMAINS = 20;
const MAX_MESSAGES = 40;
const MAX_TOOLS = 20;
const MAX_TOKENS_CAP = 700;

// FREE models only — the proxy can never spend money on paid models.
const ALLOWED_MODELS = new Set([
  "nvidia/nemotron-3.5-super-vl:free",
  "particle-ai/particle-1:free",
]);
const DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl:free";

const memoryRates = new Map(); // best-effort when no KV binding

export function capFor(kind) {
  return kind === "search" ? SEARCH_DAILY_CAP : CHAT_DAILY_CAP;
}

export function rateKey(kind, ip, day) {
  return `${kind}:${ip}:${day}`;
}

export function todayUtc(now = new Date()) {
  return now.toISOString().slice(0, 10);
}

// Pure cap decision (unit-testable): count is today's count BEFORE
// this request.
export function rateAllowed(kind, count) {
  return Number(count || 0) < capFor(kind);
}

export function isLocalhostOrigin(origin) {
  if (!origin) return false;
  try {
    const url = new URL(origin);
    return (url.protocol === "http:" || url.protocol === "https:") &&
      (url.hostname === "127.0.0.1" || url.hostname === "localhost");
  } catch {
    return false;
  }
}

export function validDomain(domain) {
  return typeof domain === "string" && domain.length <= 100 &&
    /^[a-z0-9-]+(\.[a-z0-9-]+)+$/i.test(domain);
}

function corsHeaders(request) {
  const origin = request.headers.get("Origin") || "";
  if (!isLocalhostOrigin(origin)) return {};
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Vary": "Origin",
  };
}

function json(request, status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...corsHeaders(request) },
  });
}

function clientIp(request) {
  return request.headers.get("CF-Connecting-IP") ||
    (request.headers.get("X-Forwarded-For") || "").split(",")[0].trim() ||
    "unknown";
}

async function checkAndCountRate(env, kind, ip) {
  const key = rateKey(kind, ip, todayUtc());
  if (env && env.RATE_KV) {
    const current = Number(await env.RATE_KV.get(key)) || 0;
    if (!rateAllowed(kind, current)) return false;
    // 2-day TTL so yesterday's counters clean themselves up.
    await env.RATE_KV.put(key, String(current + 1),
      { expirationTtl: 172800 });
    return true;
  }
  // In-memory fallback: per-isolate, resets on redeploy/restart.
  // Best-effort only — bind RATE_KV for real caps (see README).
  const day = todayUtc();
  for (const k of memoryRates.keys()) {
    if (!k.endsWith(":" + day)) memoryRates.delete(k);
  }
  const current = memoryRates.get(key) || 0;
  if (!rateAllowed(kind, current)) return false;
  memoryRates.set(key, current + 1);
  return true;
}

async function readJsonBody(request, maxBytes) {
  const declared = Number(request.headers.get("Content-Length") || 0);
  if (declared > maxBytes) return null;
  const text = await request.text();
  if (text.length > maxBytes) return null;
  try {
    const data = JSON.parse(text);
    return (data && typeof data === "object") ? data : null;
  } catch {
    return null;
  }
}

async function handleSearch(request, env) {
  if (!env.EXA_API_KEY) {
    return json(request, 503, { error: "search not configured" });
  }
  const body = await readJsonBody(request, MAX_SEARCH_BODY);
  if (!body || typeof body.query !== "string" ||
      body.query.trim().length < 3 ||
      body.query.length > MAX_QUERY_CHARS) {
    return json(request, 400, { error: "invalid search request" });
  }
  const domains = Array.isArray(body.domains)
    ? body.domains.filter(validDomain).slice(0, MAX_DOMAINS)
    : [];
  const maxResults = Math.max(1,
    Math.min(Number(body.max_results) || 5, 10));
  if (!await checkAndCountRate(env, "search", clientIp(request))) {
    return json(request, 429, { error: "daily search limit reached" });
  }
  const payload = {
    query: body.query,
    numResults: maxResults,
    contents: { text: { maxCharacters: 1000 } },
  };
  if (domains.length) payload.includeDomains = domains;
  let upstream;
  try {
    upstream = await fetch("https://api.exa.ai/search", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-api-key": env.EXA_API_KEY,
      },
      body: JSON.stringify(payload),
    });
  } catch {
    return json(request, 502, { error: "search upstream unavailable" });
  }
  if (upstream.status === 429) {
    return json(request, 429, { error: "search rate limited, retry later" });
  }
  if (!upstream.ok) {
    // Status only (401 = secret wrong/swapped) — never body/keys.
    return json(request, 502, { error: "search upstream unavailable",
      upstream_status: upstream.status });
  }
  const data = await upstream.json().catch(() => null);
  const results = ((data && data.results) || []).slice(0, 10).map((item) => ({
    title: String(item.title || "").slice(0, 300),
    url: String(item.url || "").slice(0, 500),
    snippet: String(item.text || "").slice(0, 1000),
    published_date: String(item.publishedDate || "").slice(0, 40),
  })).filter((item) => item.url);
  return json(request, 200, { results });
}

async function handleChat(request, env) {
  if (!env.OPENROUTER_API_KEY) {
    return json(request, 503, { error: "chat not configured" });
  }
  const body = await readJsonBody(request, MAX_CHAT_BODY);
  if (!body || !Array.isArray(body.messages) ||
      body.messages.length < 1 || body.messages.length > MAX_MESSAGES) {
    return json(request, 400, { error: "invalid chat request" });
  }
  for (const message of body.messages) {
    if (!message || typeof message !== "object" ||
        !["system", "user", "assistant", "tool"].includes(message.role)) {
      return json(request, 400, { error: "invalid chat request" });
    }
  }
  const model = ALLOWED_MODELS.has(body.model) ? body.model : DEFAULT_MODEL;
  const tools = Array.isArray(body.tools)
    ? body.tools.slice(0, MAX_TOOLS) : undefined;
  if (!await checkAndCountRate(env, "chat", clientIp(request))) {
    return json(request, 429, { error: "daily chat limit reached" });
  }
  const payload = {
    model,
    messages: body.messages,
    max_tokens: Math.max(1,
      Math.min(Number(body.max_tokens) || MAX_TOKENS_CAP, MAX_TOKENS_CAP)),
    temperature: Math.max(0, Math.min(Number(body.temperature ?? 0.2), 1)),
  };
  if (tools && tools.length) payload.tools = tools;
  let upstream;
  try {
    upstream = await fetch("https://openrouter.ai/api/v1/chat/completions", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${env.OPENROUTER_API_KEY}`,
        "X-Title": "Price Fetcher Agent",
      },
      body: JSON.stringify(payload),
    });
  } catch {
    return json(request, 502, { error: "chat upstream unavailable" });
  }
  if (upstream.status === 429) {
    return json(request, 429, { error: "chat rate limited, retry later" });
  }
  if (!upstream.ok) {
    return json(request, 502, { error: "chat upstream unavailable",
      upstream_status: upstream.status });
  }
  const data = await upstream.json().catch(() => null);
  if (!data || !Array.isArray(data.choices)) {
    return json(request, 502, { error: "chat upstream unavailable" });
  }
  // Pass through choices/usage only — never headers or secrets.
  return json(request, 200, {
    choices: data.choices,
    usage: data.usage || {},
    model: data.model || model,
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin") || "";
    if (origin && !isLocalhostOrigin(origin)) {
      return json(request, 403, { error: "origin not allowed" });
    }
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(request) });
    }
    if (request.method === "GET" && url.pathname === "/health") {
      return json(request, 200, {
        ok: true,
        service: "price-fetcher-proxy",
        search: Boolean(env.EXA_API_KEY),
        chat: Boolean(env.OPENROUTER_API_KEY),
      });
    }
    if (request.method === "POST" && url.pathname === "/search") {
      return handleSearch(request, env);
    }
    if (request.method === "POST" && url.pathname === "/chat") {
      return handleChat(request, env);
    }
    return json(request, 404, { error: "not found" });
  },
};
