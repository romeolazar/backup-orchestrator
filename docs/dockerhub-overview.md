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

## What's new in 0.4.6

**Deletions that fail**
- When rsync cannot delete something on the destination (typically files owned by root while the transfer runs as another user), the run now says so: **"Needs manual action"** in the log, in the run summary, in the e-mail (a highlighted box) and on Telegram. The message names the folder and what to do (delete it as an administrator or fix the owner). If rsync skips all deletions because of an I/O error, that is reported too.

**Telegram**
- The message is reorganized into short sections: headline and route, what needs attention, then a few lines with the key numbers (transferred, deleted, failed, duration and speed, free space, source size).

**Exclude patterns**
- **lost+found** is now part of the common exclusions. The button is called **Add common system files and folders**.

**Interface**
- Long paths now wrap in the Repositories table, the Profiles table and the Active transfers card, instead of being cut off.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.

Older releases: https://github.com/romeolazar/backup-orchestrator/blob/main/CHANGELOG.md
