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

## What's new in 0.4.5

**Run output and logs**
- The **full log of a run is kept** (up to 4 MB; for bigger ones the start and the end). Before, only the last 400 lines were saved, so the first part of a long dry run, with the `deleting ...` lines, was lost. Progress ticks are no longer stored as log lines.
- The output dialog has a **filter**, a **deleting** button that shows only deletions, **Copy** (copies what is filtered) and **Download log** (a `.log` file).

**Deletions**
- The summary of a Sync or Mirror run says how many files and folders were deleted, for example "617 deleted (282 files, 335 folders)".
- Telegram and e-mail messages show the same breakdown and the first deleted names (8 in Telegram, 20 in e-mail). For a dry run they say "Would delete".

**Fixes**
- The **Copy** buttons (the profile command and the run output) did not work when the app is opened over plain `http://`, because browsers only allow the clipboard API on https or localhost. They now fall back to a method that works on http.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser. Logs of runs made before the update stay as they were saved.

Older releases: https://github.com/romeolazar/backup-orchestrator/blob/main/CHANGELOG.md
