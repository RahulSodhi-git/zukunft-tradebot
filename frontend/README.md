# Zukunft Trading Frontend

Static frontend for Zukunft Trading.

## Local use

Serve this folder with a static server. The live flow is `account.html` -> `portal.html` -> `trading.html`. Demo and Live signup have no payment step.

The account page calls the local backend when opened from `file://`, `localhost`, or `127.0.0.1`:

```text
http://localhost:5050
```

When deployed online, it calls:

```text
https://zukunft-trading-backend.onrender.com
```

You can override this before the page script loads by setting:

```html
<script>
  window.ZUKUNFT_API_URL = "https://your-api-url";
</script>
```

## Vercel

Deploy this folder as a static project. `index.html` and `zukunft-trading.html` must stay identical. Main-branch pushes deploy the production website through the existing GitHub/Vercel connection.

## Performance and verification

Run `node test-account.cjs`, `node test-portal.cjs`, `node test-performance.cjs` and `node test-animations.cjs` before publishing. CI also runs these checks. The performance check limits the homepage payload including the animated hero and market banner to 100 KiB (gzip text plus WebP artwork), limits mascot file sizes, and tests request cancellation and single-attempt POST behavior. Portal tests include 1,000 mocked page lifecycles, parallel startup reads, and hidden-tab polling behavior. These are not live order or email tests.

The original moving canvas hero is retained with cached background/card layers, a 30 fps cap, a bounded pixel budget, and a single animation loop. It stops while hidden or offscreen and respects reduced-motion preferences. Static SVG artwork is only its loading/unsupported-browser fallback. Icons are inline Lucide SVGs (see `LUCIDE-LICENSE.txt`), and mascots use resized WebP files. Translation loads only for a selected non-English language. Account connections use self-hosted DM Sans WOFF2 fonts (see `fonts/OFL.txt`). No new analytics or external tracking was added. Hidden trading tabs stop polling; unchanged trade rows keep their DOM nodes.

## Live market ribbon

The ribbon immediately follows About and moves left to right. A viewport-sized pool of cards cycles through the complete market universe; View all opens the searchable list. Hover and Pause stop movement. Prices and rolling 24-hour changes come from one public Binance mini-ticker WebSocket: `wss://fstream.binance.com/market/ws/!miniTicker@arr`. No API keys, account information or orders are involved. Only displayed prices are repainted, in batches. The socket pauses in background tabs and disconnects after the ribbon has been offscreen for 15 seconds. Reconnection backs off and stops after six unsuccessful attempts until the visitor chooses Reconnect or goes online again. A green Live state requires valid incoming quotes; unavailable quotes remain blank.

`market-universe.json` is the published symbol snapshot, filtered identically to `crypto_perp_symbols()` in the original read-only tradebot repository: active USDT perpetuals with COIN/PREMARKET underlying types. A single background `exchangeInfo` request refreshes the names, cached for six hours per browser. The snapshot contains no saved prices. The ribbon displays market coverage, not the customer's open positions or a promise that every market passes the bot's liquidity/strategy filters.

Runtime CSS and JavaScript URLs include a release query string. Bump that string in referencing HTML when changing a cached asset. Vercel gives scripts/styles a one-hour browser cache and WebP/WOFF2 a one-day cache. Private API responses are fetched with `cache: no-store`; POSTs are never automatically retried.

For local performance audits run `node test-server.cjs` and point Lighthouse at `http://127.0.0.1:5092/` and `/account`. The local account page expects the local backend on port 5050. `node preview.cjs` provides separate fake-data connection/trading previews on port 5091; it never places exchange orders.

Render Free can sleep after 15 idle minutes. Its first API request can therefore remain slow even after frontend optimizations. Forms show a slow-service message and apply a bounded request timeout; static pages do not wait for backend readiness. Do not mask this hosting limitation by repeatedly pinging the service or displaying invented connection status. The customer trading worker remains a separate deployment.
