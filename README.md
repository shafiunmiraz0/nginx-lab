# NGINX config lab (Docker)

Test any NGINX configuration locally, including the **headers-more** module that
removes the `Server` header completely. Based on Ubuntu 26.04, same packages as
a real server.

## Layout

```
.
├── docker-compose.yml      # nginx + scanner services
├── Dockerfile              # ubuntu:26.04 + nginx + libnginx-mod-http-headers-more-filter
├── run.sh                  # build -> nginx -t -> up -> verify headers
├── conf/
│   ├── nginx.conf          # main config (http {} block)
│   └── conf.d/
│       └── default.conf    # server blocks, /scan proxy, add more *.conf files here
├── scanner/                # sidecar that fetches external sites (no CORS limits)
│   ├── Dockerfile
│   └── server.py           # GET /scan?url=... -> status + all headers as JSON
└── html/                   # site content (header inspector + grader page)
```

## Header inspector

<http://localhost:8080> is a live header inspector — it fetches `/`, `/headers`
and `/api/info` every 3s and prints **every response header** for each, plus:

- **Verdict banner** — ✅ green if the `Server` header is not sent, ❌ red with
  the exact value if it is
- **Grade report card** — an exact **Mozilla HTTP Observatory** report: letter
  grade `A+ … F`, `Score: N / 100`, `Tests Passed: N / 12`, and a table with
  Mozilla's *Test / Score / Reason / Recommendation* columns (plus the nginx
  directive that fixes each failure)
- **Scoring card** — fully dynamic: pick a preset, toggle every test, override
  every penalty. Saved in `localStorage`.
- **Grade badge** on every endpoint card (local and scanned)

### Scoring = Mozilla's methodology

The score starts at **100** and only ever loses points — each failing test
subtracts its penalty (clamped at 0), then the score is mapped to a letter with
Mozilla's grade chart (`100 → A+`, `95/90 → A`, `85 → A−`, `80 → B+`,
`75/70 → B`, …, `<25 → F`, rounded down to a multiple of 5). This reproduces
Mozilla's numbers exactly — e.g. a site with no CSP and external scripts
without SRI scores **70/100, B, 10/12 tests passed**, just like
<https://observatory.mozilla.org>.

The 12 tests (same order and same wording as Mozilla's report):

| Test | Penalty when failing |
|---|---|
| Content Security Policy (CSP) | −25 missing/unparseable, −20 unsafe, −10 `unsafe-eval` |
| Cookies | −40/−10 session cookie w/o `Secure`, −30 w/o `HttpOnly`, −20/−5 cookie w/o `Secure`, −20 bad `SameSite` |
| CORS | −50 if `Access-Control-Allow-Origin: *` |
| Redirection | −20 no HTTP→HTTPS redirect, −10 http hop first, −5 cross-host |
| Referrer-Policy | −5 for `origin` / `origin-when-cross-origin` / `unsafe-url` |
| HSTS | −20 missing (HTTPS sites), −10 `max-age` < 6 months |
| SRI | −50 external scripts over HTTP, −20 w/ mixed, −5 external HTTPS w/o `integrity` |
| X-Content-Type-Options | −5 missing/unrecognized |
| X-Frame-Options | −20 missing/unrecognized (CSP `frame-ancestors` counts) |
| COEP / COOP | −10 unrecognized; **missing is fine** (0 Passed) |
| CORP | neutral `–` when missing (defaults to `cross-origin`) |

HSTS ≥ 6 months passes but still recommends `includeSubDomains; preload` →
[hstspreload.org](https://hstspreload.org/). Neutral (`–`) results count as
passed, matching Mozilla's *Tests Passed* counter.

### Dynamic scoring

The **Scoring** card controls the grade live:

- **Presets** — `Mozilla Observatory — exact` (the 12 tests above, nothing
  else) and `Mozilla + hardening extras` (adds Server-header-hidden,
  X-Powered-By-removed, Permissions-Policy and *X-XSS-Protection must NOT be
  set*)
- **Per-test checkbox** — disable any test entirely (shown as `off`)
- **Per-test penalty** — any number; leave it empty for Mozilla's automatic
  penalty for the actual result
- Editing anything switches the preset to `Custom`; *Reset to Mozilla* restores
  defaults. Everything persists in `localStorage` (`nginx-lab-state-v2`)

The tests live in the `TESTS` array in `html/index.html` — edit them to match
your own policy.

## Scan other sites

Type any public site into the scan box (e.g. `https://example.com`) and hit
**Scan** (or Enter). It is fetched **server-side** by the `scanner` container —
browsers can't read other sites' headers directly because of CORS — and appears
as a card with its own grade; scanned sites also count toward the overall grade.

- Shows status, timing, redirect chain and **all** response headers
- Chips list your scanned sites; ✕ removes one
- Cookies, HTML body (for SRI) and an `http://` probe (for the Redirection
  test) are collected too — everything Mozilla's grader needs
- Scans run on demand (Refresh button / adding a site), not on the 3s timer,
  so you don't hammer other people's servers
- **SSRF guard:** private / loopback / link-local targets (e.g. `localhost`,
  `192.168.x.x`) are rejected — scan the local site via its own cards instead

## Usage

Edit any file under `conf/` or `html/`, then:

```bash
./run.sh
```

This rebuilds the image with your config, runs `nginx -t`, restarts the
container, and prints the response headers (fails if the `Server` header is
still there).

Manual steps:

```bash
docker compose up -d --build      # apply changes
docker compose exec nginx nginx -t    # validate current config
curl -I http://localhost:8080         # check headers
curl 'http://localhost:8080/scan?url=https://example.com'   # test the scanner
docker compose logs -f                # logs (both services)
docker compose down                    # stop
```

Site: <http://localhost:8080> — change the port in `docker-compose.yml`.

## Key config (conf/nginx.conf)

```nginx
include /etc/nginx/modules-enabled/*.conf;   # loads headers-more module

http {
    server_tokens off;
    more_clear_headers Server;   # Server header completely removed

    include /etc/nginx/conf.d/*.conf;
}
```

| Configuration | Result |
|---|---|
| `server_tokens off;` | Hides NGINX version, keeps `Server: nginx` |
| `more_clear_headers Server;` | Removes `Server` header completely |
| `more_set_headers 'Server: Apache';` | Replaces the `Server` header |

## Optional: test HTTPS

Generate a self-signed cert and add a TLS server block in `conf/conf.d/`:

```bash
mkdir -p certs
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout certs/key.pem -out certs/cert.pem -subj "/CN=localhost"
```

```nginx
# conf/conf.d/ssl.conf  (bake certs/ into the image via the Dockerfile COPY)
server {
    listen 443 ssl;
    server_name localhost;

    ssl_certificate     /etc/nginx/certs/cert.pem;
    ssl_certificate_key /etc/nginx/certs/key.pem;

    root  /var/www/html;
    index index.html;
}
```

Then map `8443:443` in `docker-compose.yml` and test with
`curl -kI https://localhost:8443`.

**Note:** Hiding the `Server` header only reduces passive fingerprinting — it
does not make NGINX more secure or replace patching and hardening.
