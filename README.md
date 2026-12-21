# Backup Orchestrator

One small Docker app that copies data between your NAS devices: backups with snapshots, one-way sync,
two-way mirror and move/archive, over **SMB**, **NFS** or local folders. It can **wake a standby NAS with
Wake-on-LAN**, run the job, and **power it off** again.

![icon](assets/icon-128.png)

* Web UI on one page: **Sources**, **Profiles**, **Active transfers**, **Logs** (light and dark theme).
* Engines: `rsync` and `rclone` (bisync for two-way mirror).
* Everything in the UI is in English.

## Run it

On the NAS (Linux Docker host, e.g. UGREEN UGOS):

```bash
docker compose up -d --build
# UI: http://<nas-ip>:8080
```

`docker-compose.yml` uses `network_mode: host` (so Wake-on-LAN broadcasts reach your LAN) and the
capabilities `SYS_ADMIN` + `DAC_READ_SEARCH` (needed to mount SMB/NFS shares inside the container).
Bind-mount host folders you want to use as **Local** sources, for example
`- /volume1/usb-backup:/host/usb-backup`, then add `/host/usb-backup` as a Local source.

On a Mac with Docker Desktop (for trying it out; Wake-on-LAN cannot work there):

```bash
docker compose -f docker-compose.dev.yml up --build   # http://localhost:8080
```

Optional environment variables: `BO_USER` / `BO_PASSWORD` (HTTP basic auth for the UI),
`BO_PORT` (default 8080), `BO_MAX_PARALLEL` (default 2 jobs at a time), `TZ`.

## Concepts

**Source**: a place data lives. SMB share, NFS export, or a folder on the Docker host. A source can be a
*standby host*: give it a MAC address and Backup Orchestrator wakes it before a job and (optionally) powers
it off afterwards **only if the job woke it**. A NAS that was already running is never shut down.

**Profile**: what to copy from one source/folder to another, with which type, engine and schedule.

| Type | What happens | Engine |
|---|---|---|
| Backup (incremental) | Copies new and changed files. Never deletes in the destination. | rsync, rclone |
| Backup with snapshots | Each run makes a dated folder; unchanged files are hard-linked to the previous one. Retention keeps the newest snapshot of the last N days, weeks and months. | rsync |
| Sync (one-way) | Destination becomes identical to the source, deletions included. | rsync, rclone |
| Two-way mirror | Changes on both sides are propagated, conflicts renamed not lost; aborts if >50% would be deleted. | rclone bisync |
| Move / archive | Copies files older than N days, then removes each from the source after it transferred successfully. | rsync, rclone |

Automatic transfer: every 5 / 15 / 30 / 60 / 120 minutes, custom, or manual only.

### Safety rules built in

* Profiles that delete files (**Sync, Two-way mirror, Move**) always start with a **dry run**. Scheduled
  runs are skipped until you have run (and reviewed) that dry run. Changing source, destination, type,
  engine, conflict rule, age or excludes asks for a new dry run.
* Hard links for snapshots: the destination must support them (local disks and NFS do; SMB only if the
  server does, Samba on ext4 or btrfs does).
* Passwords for SMB are stored encrypted (Fernet key in `/data/secret.key`), never returned by the API.
* The shutdown command runs only for hosts the job itself woke, and not while another job still uses them.

## Power-off over SSH

The power-off step runs a command you provide, typically over SSH. In the source dialog click
*Show SSH public key* and add that key to `authorized_keys` of a user on the NAS that may run `poweroff`
(on UGOS/Synology-like systems often `sudo poweroff`). Example command:

```
ssh -i /data/ssh/id_ed25519 -o StrictHostKeyChecking=accept-new admin@10.0.10.20 'sudo poweroff'
```

## Data

Everything lives under `/data` (mount it): `config.json`, `secret.key`, `runs.db` (history),
`logs/`, `ssh/`, `rclone/` and `cache/` (bisync state). Back that folder up.

## Development and tests

```bash
docker build -t backup-orchestrator:dev .
docker run --rm -e BO_DATA=/tmp/bo backup-orchestrator:dev \
  sh -c "pip install -q pytest && cd /srv && python -m pytest -q tests"
```

The tests run real `rsync` and `rclone` on local folders (every profile type), the retention logic, input
validation, and the Wake-on-LAN → job → power-off flow with the network faked.
`tests/e2e.py` is a smoke test against a running instance (used to test a real Samba and NFS server).

## Status and known limits

* Tested in Docker on a Mac: all profile types on local folders, SMB 3.0 against Samba, NFS 4.2 against a
  Linux NFS server, snapshots on both, stop button, dark/light UI.
* **Not tested on real hardware**: Wake-on-LAN to a physical NAS, shutdown over SSH, UGREEN UGOS.
  The WoL magic packet and the wake/power-off logic are unit tested, but a real NAS may need its BIOS/firmware
  option for Wake-on-LAN turned on.
* NFSv3 inside a container can need the `nolock` mount option (add it to *Mount options*).
* No per-file bandwidth limit, no e-mail/webhook notifications and no UGOS-specific integration yet.
* The web UI has optional basic auth only. Do not expose it to the internet.

## License

MIT, see `LICENSE`.
