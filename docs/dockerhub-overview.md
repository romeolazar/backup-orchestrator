# Backup Orchestrator

Back up, sync and mirror data between your NAS devices over SMB, NFS, SFTP or local folders. One page, dark and light theme, schedules, Wake-on-LAN for standby NAS devices, Telegram and e-mail notifications.

Source, docs and full changelog: https://github.com/romeolazar/backup-orchestrator

## Run it

```yaml
services:
  backup-orchestrator:
    image: romeolazar/backup-orchestrator:latest
    network_mode: host
    restart: unless-stopped
    cap_add: [SYS_ADMIN, DAC_READ_SEARCH]
    security_opt: [apparmor:unconfined]
    devices: ["/dev/fuse:/dev/fuse"]   # only needed for SFTP repositories
    environment:
      TZ: Europe/Bucharest
    volumes:
      - ./data:/data
```

Open `http://<host>:8787`. Images for linux/amd64 and linux/arm64.

## What's new in 0.4.9

**Usage bar**
- The bar is **yellow from 70%** and **red from 90%** used. These levels are only visual; the "repository is almost full" notification keeps its own limit (90% by default) in **Settings → Notifications**.
- The switch in **Settings → Appearance** is now **Traffic-light usage bars**: below 70% the bar is **green** instead of the accent colour. If you had "Neutral usage bars" on, the bars turn from grey to green.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.

Older releases: https://github.com/romeolazar/backup-orchestrator/blob/main/CHANGELOG.md
