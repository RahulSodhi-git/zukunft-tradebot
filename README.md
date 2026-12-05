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

Run `node test-account.cjs`, `node test-portal.cjs` and `node test-performance.cjs` before publishing. CI also runs these checks. The performance check limits the initial homepage payload to 100 KiB (gzip text plus WebP artwork), limits mascot file sizes, and tests request cancellation and single-attempt POST behavior. Portal tests include 1,000 mocked page lifecycles, parallel startup reads, and hidden-tab polling behavior. These are not live order or email tests.

The homepage uses static SVG artwork, inline Lucide icons (see `LUCIDE-LICENSE.txt`), and resized WebP mascots. Translation loads only for a selected non-English language. Account connections use self-hosted DM Sans WOFF2 fonts (see `fonts/OFL.txt`). No new analytics or external tracking was added. Hidden trading tabs stop polling; unchanged trade rows keep their DOM nodes.

Runtime CSS and JavaScript URLs include a release query string. Bump that string in referencing HTML when changing a cached asset. Vercel gives scripts/styles a one-hour browser cache and WebP/WOFF2 a one-day cache. Private API responses are fetched with `cache: no-store`; POSTs are never automatically retried.

For local performance audits run `node test-server.cjs` and point Lighthouse at `http://127.0.0.1:5092/` and `/account`. The local account page expects the local backend on port 5050. `node preview.cjs` provides separate fake-data connection/trading previews on port 5091; it never places exchange orders.

Render Free can sleep after 15 idle minutes. Its first API request can therefore remain slow even after frontend optimizations. Forms show a slow-service message and apply a bounded request timeout; static pages do not wait for backend readiness. Do not mask this hosting limitation by repeatedly pinging the service or displaying invented connection status. The customer trading worker remains a separate deployment.
