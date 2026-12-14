---
title: Reverse proxy & HTTPS
description: Put CrossPilot behind Caddy or Nginx with TLS — and disable buffering so SSE streaming works.
---

CrossPilot streams AI responses over **Server-Sent Events** on two endpoints:

- `POST /api/chat/message` — Coach H chat
- `POST /api/workouts/generate/stream` — workout generation progress + final workout

Default proxy configs buffer responses. With buffering on, a stream that should appear token by token arrives **all at once when generation completes** — the UI looks frozen for 10–30 seconds. Buffering must be disabled.

Run the container bound to localhost only (the compose file publishes `0.0.0.0`; restrict it if you front it with a proxy on the same host) and terminate TLS at the proxy.

## Caddy

```
crosspilot.example.com {
    reverse_proxy localhost:8000 {
        flush_interval -1
    }
}
```

`flush_interval -1` disables buffering — Caddy flushes every chunk immediately. Automatic HTTPS is included.

## Nginx

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    # Required for SSE streaming (chat + workout generation):
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 3600s;
}
```

Terminate TLS with certbot or your usual setup. With `ENVIRONMENT=production` (the default) auth cookies are already marked `Secure` — `COOKIE_SECURE` defaults to `true` in production, so no extra flag is needed. Set `COOKIE_SECURE=false` in `.env` only if you deliberately serve over plain HTTP. `proxy_read_timeout` is raised because generation can take longer than Nginx's default 60s.

## After HTTPS is live

Nothing to do for cookies when `ENVIRONMENT=production`: `COOKIE_SECURE` defaults to `true`, so auth cookies are marked `Secure` and HSTS (`Strict-Transport-Security: max-age=31536000; includeSubDomains`) is emitted automatically once the cookie is secure. The app also reads `X-Forwarded-Proto` (the container starts uvicorn with `--proxy-headers`), so requests arriving over TLS are reported correctly.

Only if you set `ENVIRONMENT=development` (or explicitly `COOKIE_SECURE=false`) do you need to flip `COOKIE_SECURE=true` in `.env` once HTTPS is live:

```bash
COOKIE_SECURE=true
```

## Security headers

The backend attaches baseline security headers to every response (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, a report-only CSP, and HSTS in production). You do not need to duplicate them at the proxy; if your proxy adds its own, keep the values consistent rather than stacking conflicting headers.

## Trusted proxies (FORWARDED_ALLOW_IPS)

The container starts uvicorn with `--proxy-headers` and `--forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1,::1}"`. Only peers on that list are trusted to set forwarding headers; for trusted peers, uvicorn rewrites `request.client` from `X-Forwarded-For`/`X-Real-IP`, which is what the IP-based registration rate limiter keys on. Untrusted peers keep their real transport address, so a client cannot spoof `X-Forwarded-For` to evade the limiter.

- **Proxy on the host** (Caddy/Nginx installed on the host, `proxy_pass http://127.0.0.1:8000`): the default `127.0.0.1,::1` already works.
- **Proxy as a container on the same Docker network** (Traefik, Caddy or Nginx in compose): the container sees the proxy's bridge IP, not loopback. Set the proxy's IP or network CIDR in `.env` and restart:

```bash
# Static proxy IP, or the compose network subnet:
FORWARDED_ALLOW_IPS=172.18.0.5
# or trust the whole private bridge range:
FORWARDED_ALLOW_IPS=172.16.0.0/12
```

Then verify the trust chain: `docker compose exec crosspilot sh -c 'ps aux | grep forwarded-allow-ips'` shows the effective value. Never set it to `*` — that reinstates header spoofing for every direct client.

## Checklist

1. Proxy listens on 443, forwards to `localhost:8000` (or the container address).
2. SSE unbuffered: `flush_interval -1` (Caddy) or `proxy_buffering off` (Nginx).
3. `X-Forwarded-Proto` forwarded.
4. `FORWARDED_ALLOW_IPS` in `.env` matches how the proxy reaches the container (default `127.0.0.1,::1` covers a host-installed proxy; container proxies need their IP or CIDR — see [Trusted proxies](#trusted-proxies-forwarded_allow_ips)).
5. Cookies `Secure` (automatic with `ENVIRONMENT=production`, which defaults `COOKIE_SECURE` to `true`; set it explicitly only for a non-default setup).
6. `curl -s https://crosspilot.example.com/readyz` returns `{"status":"ready","checks":{"api":"healthy","database":"healthy"}}` (HTTP 503 `{"status":"not_ready",...}` if the database is unreachable). `GET /healthz` (and the legacy `GET /health` alias) returns a lightweight `{"status":"healthy","commit_sha":"..."}` liveness payload.
