# Hosted proxy — users need NO keys (optional, host deploys once)

The app works fully in **Free mode** with zero keys (store sweep,
Starter Pack, fast answers, paste-import, graphs). This proxy is
the optional unlock that gives **every** user the agent brain +
Facebook/community search **without anyone creating or pasting an
API key**.

How it works: the host (Muhammad) deploys `worker.js` once to his
free Cloudflare account. His Exa / OpenRouter keys live **only as
Worker secrets** on Cloudflare — never in the app, this repo, or
chat. The app only knows the public `workers.dev` URL
(`proxy_url.txt` / `PRICE_PROXY_URL`). Priority per service:
**user's own keys > hosted proxy > Free mode**. If the proxy is
down, the app falls back to Free mode honestly.

## Deploy in ~10 minutes (dashboard, no commands)

1. Sign in at <https://dash.cloudflare.com> (free account).
2. **Workers & Pages → Create → Create Worker**. Name it
   `price-fetcher-proxy`, click **Deploy** (hello-world first).
3. **Edit code**: delete the sample, paste all of
   [`worker.js`](worker.js), click **Deploy**.
4. **Settings → Variables and Secrets → Add** (type: **Secret**):
   - `EXA_API_KEY` = your Exa key
   - `OPENROUTER_API_KEY` = your OpenRouter key

   Paste them only into Cloudflare. Never into chat, GitHub, the
   app, or screenshots. Then **Deploy** again if prompted.
5. *(Recommended)* **Workers & Pages → KV → Create namespace**
   named `price-fetcher-rate`. Back in the Worker:
   **Settings → Bindings → Add → KV namespace**, variable name
   exactly `RATE_KV`, select the namespace, **Deploy**.
   Without KV, daily caps are in-memory best-effort only.
6. Copy the Worker URL, e.g.
   `https://price-fetcher-proxy.<your-subdomain>.workers.dev`
7. Test it: open `<url>/health` in a browser — expect
   `{"ok":true,"service":"price-fetcher-proxy","search":true,"chat":true}`.
8. Ship it to users: put that one URL as the only non-comment line
   in **`proxy_url.txt`** in the project root, then rebuild the
   zip / push the repo. Every install then shows
   **"Connected — AI + Facebook search on, no keys needed"**.
   (Users can also paste the URL in the app's Unlock card.)

CLI alternative: `wrangler deploy` with
[`wrangler.toml`](wrangler.toml), then
`wrangler secret put EXA_API_KEY` and
`wrangler secret put OPENROUTER_API_KEY`.

## Endpoints

| Route | Does |
|---|---|
| `GET /health` | `{ok, service, search, chat}` — booleans only |
| `POST /search` | Forwards to Exa with the server secret; returns `{results:[{title,url,snippet,published_date}]}` |
| `POST /chat` | Forwards to OpenRouter, **free-model allowlist only**, `max_tokens` capped at 700, tool passthrough |

## Abuse protection + quota honesty

- **Per-IP daily caps:** search **60/day**, chat **30/day**
  (KV-backed when `RATE_KV` is bound).
- Request-size, query-length (300 chars), domain, message and
  tool-count caps. CORS allows **localhost origins only**
  (the app runs on 127.0.0.1). Generic errors; keys never appear
  in responses or logs.
- **Your free tiers are shared across all users.** OpenRouter free
  is ~50 requests/day total (1,000/day after ≥$10 credits) and Exa
  free is ~2,500 searches/month — the caps stop one user burning
  it all, but heavy shared use will still hit the upstream limit,
  and the app then falls back to Free mode with an honest note.
  Users who want their own quota can paste their own free keys in
  the Unlock card (own keys always win).
- Rotate/revoke anytime: change the secret in Cloudflare, or
  delete the Worker — installs fall back to Free mode, nothing
  breaks. Never commit a real key anywhere; if one leaks, revoke
  it at the provider first.
