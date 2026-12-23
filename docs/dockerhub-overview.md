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

## What's new in 0.4.10

**Usage bar**
- **Traffic-light usage bars on** (Settings → Appearance): green below 70%, yellow from 70%, red from 90%.
- **Off**: the bars use the accent colour only, however full the repository is. The "almost full" notification still applies.

**Appearance**
- The **Neutral app title** switch is gone; the title always takes the accent colour.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.
- If you had the usage bar switch on, it stays on.

Older releases: https://github.com/romeolazar/backup-orchestrator/blob/main/CHANGELOG.md
