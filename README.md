# NGINX config lab (Docker)

Test any NGINX configuration locally, including the **headers-more** module that
removes the `Server` header completely. Based on Ubuntu 26.04, same packages as
a real server.

## Layout

```
.
├── docker-compose.yml
├── Dockerfile              # ubuntu:26.04 + nginx + libnginx-mod-http-headers-more-filter
├── run.sh                  # build -> nginx -t -> up -> verify headers
├── conf/
│   ├── nginx.conf          # main config (http {} block)
│   └── conf.d/
│       └── default.conf    # server blocks, add more *.conf files here
└── html/                   # site content (incl. the header inspector page)
```

## Header inspector

<http://localhost:8080> is a live header inspector — it fetches `/`, `/headers`
and `/api/info` every 3s and prints **every response header** for each, plus a
verdict banner:

- ✅ green — `Server` header is **not sent** (`more_clear_headers` working)
- ❌ red — `Server` header present (value shown)

No browser devtools needed. To inspect another endpoint, add it to the
`ENDPOINTS` array in `html/index.html`.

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
docker compose logs -f                # logs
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
