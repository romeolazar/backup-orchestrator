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

## What's new in 0.4.4

**Profiles**
- The profile dialog now shows the **exact command** that will run (rsync, rclone or the archive description), with repository names instead of internal paths, a Copy button and an info bubble. It updates as you change the type, folders, excludes or engine, and notes what `--delete` or `--remove-source-files` will do. A dry run is the same command with `--dry-run`.
- Every run writes the command it executed to the **Logs** (`Command: ...`).
- **Exclude patterns:** new profiles start with common junk excluded: NAS recycle bins and snapshots (`#recycle`, `@eaDir`, `#snapshot`), macOS files (`.DS_Store`, `._*`, `.Spotlight-V100` and others) and Windows files (`Thumbs.db`, `desktop.ini`, `$RECYCLE.BIN`, `System Volume Information`). In existing profiles, the button **Add common system files** adds the ones that are missing.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser. Existing profiles keep their excludes as they are.

Older releases: https://github.com/romeolazar/backup-orchestrator/blob/main/CHANGELOG.md
