# MemPalace VPS Deployment (Luda's fork)

Internal notes for Eugene's deployment of MemPalace on the madeops VPS. Not part of upstream.

## Current state (2026-04-12 evening)

- **Server side (VPS 72.60.114.238):** container `mempalace` is up at `/opt/mempalace/`, palace data mounted (5,183 drawers), mcp-proxy serving SSE internally, Traefik router registered.
- **Blocking:** DNS A record `mempalace.madeops.com` → `72.60.114.238` needs to be added in Hostinger hPanel. Until it propagates, Let's Encrypt cert issuance fails with NXDOMAIN.
- **Client side:** still using local stdio MCP. Cutover to remote SSE happens after cert is issued.

## Architecture

```
client (any machine)
        │  SSE + Authorization: Basic base64(mempalace:<token>)
        ▼
  Traefik (existing) — mempalace.madeops.com, mytlschallenge cert
        │  BasicAuth middleware
        ▼
  mempalace container :8080
   ├─ mcp-proxy (SSE ↔ stdio bridge, --named-server mempalace)
   └─ python3 -m mempalace.mcp_server   (stdio child)
        │
        ▼
  /opt/mempalace/data → /root/.mempalace (palace + KG + identity + config)
```

- Joins existing `proxy` Docker network. Does NOT touch madeops-app / traefik / postgres / redis.
- Isolated compose project at `/opt/mempalace/docker-compose.yml`.
- Built-on-VPS from the source copy at `/opt/mempalace/src/`.

## Critical gotchas (learned the hard way this session)

1. **chromadb must be pinned to `1.5.7`.** The local palace was written by 1.5.7; older chromadb versions (the 0.5–0.6 range pinned in `pyproject.toml`) cannot read the file format. Install with `--only-binary :all:` then install mempalace with `--no-deps` to bypass the pyproject pin.
2. **mcp-proxy CLI shape:** use `--named-server mempalace "python3 -m mempalace.mcp_server"`. The bare positional `-- python3 -m ...` form is broken because argparse eats `--` as `command_or_url` and `-m` as a flag.
3. **Traefik BasicAuth escaping:** inline the `htpasswd` hash in the compose label with `$` doubled to `$$`. Do NOT route the hash through a `.env` variable — compose re-interprets `$K/W` substrings inside bcrypt hashes as variable references and mangles the hash. `docker compose config` output still shows `$$` but the actual label value delivered to Traefik resolves to single `$` — verify with `docker inspect mempalace --format '{{ index .Config.Labels "traefik.http.middlewares.mempalace-auth.basicauth.users" }}'`.
4. **Windows Docker Desktop SQLite locking:** binding `C:\Users\ET070\.mempalace` into a Linux container fails SQLite WAL mode with `disk I/O error`. Use a named volume or test on the VPS directly. Not an issue on Linux hosts.

## Secrets

- **Token location:** `/opt/mempalace/.env` on VPS (file mode 600). Also held in 1Password / local notes if you stashed it.
- **Never commit `.env`, the token, or the htpasswd hash.** The `.dockerignore` excludes `.env`; make sure it stays that way.
- To rotate: `htpasswd -nbB mempalace <new-token>`, replace the hash in `/opt/mempalace/docker-compose.yml` (with `$` doubled to `$$`), then `docker compose up -d` in `/opt/mempalace/`.

## Next steps (when you pick this up)

1. **Add DNS A record** in Hostinger hPanel: `mempalace` → `72.60.114.238`, TTL 300 (or default). madeops.com nameservers: `ns1/ns2.dns-parking.com`.
2. **Watch cert issuance:**
   ```bash
   ssh -i ~/.ssh/madeops_vps root@72.60.114.238 'docker logs traefik 2>&1 | grep mempalace | tail -10'
   ```
   Wait for the NXDOMAIN errors to stop and a "Certificate obtained" line to appear (usually 1–3 min after DNS propagates).
3. **Verify from outside:**
   ```bash
   # Should 401 without auth
   curl -sI https://mempalace.madeops.com/servers/mempalace/sse
   # Should stream SSE events with auth
   curl -u "mempalace:<TOKEN>" --max-time 3 -N https://mempalace.madeops.com/servers/mempalace/sse
   ```
4. **Cut over Windows client** (replace `<TOKEN>` and `<B64>` with real values — `<B64>` is `base64("mempalace:<TOKEN>")`):
   ```bash
   claude mcp remove mempalace --scope user
   claude mcp add --scope user --transport sse mempalace \
     https://mempalace.madeops.com/servers/mempalace/sse \
     --header "Authorization: Basic <B64>"
   ```
   Keep local `~/.mempalace/` as a warm backup for 2 weeks.
5. **Repeat step 4 on office machine** (and any other machine). No local install, no palace data — just the MCP client config.

## Rollback

```bash
ssh -i ~/.ssh/madeops_vps root@72.60.114.238 'cd /opt/mempalace && docker compose down'
# Each client: claude mcp remove mempalace --scope user, then re-add local stdio version
```

Local `~/.mempalace/` on the Windows machine is untouched and remains the authoritative backup until the remote deploy is proven stable.

## Reference files

- Full plan: `C:\Users\ET070\.claude\plans\noble-hopping-lake.md` (Windows machine only — not in git)
- VPS compose: `/opt/mempalace/docker-compose.yml`
- VPS env: `/opt/mempalace/.env` (600)
- VPS source copy: `/opt/mempalace/src/` (extracted from local tarball)
- VPS palace data: `/opt/mempalace/data/`
