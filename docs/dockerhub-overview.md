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

## What's new in 0.4.8

**E-mail**
- A banner in the colour of the status, with the logo, **Backup Orchestrator** and the event (for example "Finished successfully · dry run").
- The app's font, **JetBrains Mono**. Apple Mail loads it from Google Fonts; Gmail and Outlook show a monospace font from your system.

**Usage bar**
- Almost full is now **yellow**, and 95% and above **red**, so the warning no longer looks like an orange accent.
- New switch **Neutral usage bars** in **Settings → Appearance**: the bar stays grey instead of taking the accent colour.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.

Older releases: https://github.com/romeolazar/backup-orchestrator/blob/main/CHANGELOG.md
