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

## What's new in 0.4.7

**Repository almost full**
- A new alert (Telegram, e-mail and the log) when a repository is used above **90%**, and once more at 95%. Change the limit or set it to 0 in **Settings → Notifications**. Space is checked when a repository is mounted or tested and after each transfer; the usage bar in the table turns amber, then red.

**Vanished files**
- A "file has vanished" warning now names the files.
- Over SMB, a name with characters SMB does not allow (such as `?` or `:`, or a trailing space or dot) shows up as a short name like `D53DFX~Q` and is **not copied**. The run now says so under "Needs manual action": rename the file, or connect that server with SFTP or NFS.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.
- To use SFTP repositories the container needs `devices: ["/dev/fuse:/dev/fuse"]`, which the compose files include. Add it if your copy is older.

Older releases: https://github.com/romeolazar/backup-orchestrator/blob/main/CHANGELOG.md
