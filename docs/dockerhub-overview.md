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

## What's new in 0.4.3

**Repositories**
- Every column header can be sorted (click it: ascending, descending, back to default). Type, Power and Status also have a filter in the header, which replaces the two dropdowns next to the search box.

**Profiles**
- A small icon in front of each profile name, chosen from keywords in the name: video, music, photos, documents, database, code, configuration, phone, mail, games, downloads and backup or archive. Other names get a folder.

**History**
- Shows how many runs exist ("Showing 25 of 140 runs") and has a page size choice (10, 25, 50 or 100) next to **Show more**.

**E-mail notifications**
- A new, more detailed design: result badge, cards for files transferred, data sent, deleted, duration, speed and source size, a free-space bar for the destination, and the last lines of the log on warnings and errors.
- The **full log can be attached** as a `.log` file. Settings, E-mail, "Attach the full log": only for warnings and errors (default), always, or never.

**Footer**
- Link to Docker Hub next to GitHub.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser. Nothing else changes in the compose file.

Older releases: https://github.com/romeolazar/backup-orchestrator/blob/main/CHANGELOG.md
