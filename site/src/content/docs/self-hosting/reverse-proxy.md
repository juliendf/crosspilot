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

Terminate TLS with certbot or your usual setup. `proxy_read_timeout` is raised because generation can take longer than Nginx's default 60s.

## After HTTPS is live

Set in `.env` and restart:

```bash
COOKIE_SECURE=true
```

so auth cookies are marked `Secure`. The app also reads `X-Forwarded-Proto` (the container starts uvicorn with `--proxy-headers`), so requests arriving over TLS are reported correctly.

## Checklist

1. Proxy listens on 443, forwards to `localhost:8000` (or the container address).
2. SSE unbuffered: `flush_interval -1` (Caddy) or `proxy_buffering off` (Nginx).
3. `X-Forwarded-Proto` forwarded.
4. `COOKIE_SECURE=true` in `.env`.
5. `curl -s https://crosspilot.example.com/readyz` returns `{"status":"ready","checks":{"api":"healthy","database":"healthy"}}` (HTTP 503 `{"status":"not_ready",...}` if the database is unreachable). `GET /healthz` (and the legacy `GET /health` alias) returns a lightweight `{"status":"healthy","commit_sha":"..."}` liveness payload.
