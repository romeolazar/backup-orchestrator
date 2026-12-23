<p align="center"><img src="assets/icon-128.png" width="96" alt="Backup Orchestrator icon"></p>

<h1 align="center">Backup Orchestrator</h1>

<p align="center">
Back up, sync and mirror data between your NAS devices over <b>SMB</b>, <b>NFS</b>, <b>SFTP</b> or local folders.<br>
Wake a standby NAS with <b>Wake-on-LAN</b>, run the job, and power it off again.<br>
One small Docker container, one page.
</p>

<p align="center">
<a href="https://hub.docker.com/r/romeolazar/backup-orchestrator"><img alt="Docker Hub" src="https://img.shields.io/docker/v/romeolazar/backup-orchestrator?label=docker%20hub&sort=semver"></a>
<img alt="Platforms" src="https://img.shields.io/badge/platforms-amd64%20%7C%20arm64-blue">
<a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-green"></a>
</p>

![Backup Orchestrator, light theme](docs/screenshot-light.png)

<details><summary>Dark theme, folder browser and the profile editor</summary>

![Dark theme](docs/screenshot-dark.png)
![Folder browser](docs/screenshot-browse.png)
![Profile editor](docs/screenshot-profile.png)
</details>

## Features

* **Repositories**: SMB shares, NFS exports (v3, 4.0 to 4.2), SFTP servers and folders on the Docker host, in one searchable table. Passwords are stored encrypted. SFTP signs in with a password or with the app's own SSH key and is mounted with sshfs, so the container needs `/dev/fuse` (already in the compose files).
* **Real progress**: rsync jobs first scan what will actually be copied, then show an exact percentage, files done, speed and ETA. The activity label follows the job: Backing up, Syncing, Mirroring, Moving, Creating snapshot.
* **Notifications**: Telegram messages and HTML e-mail summaries (SMTP) when a job starts, finishes, warns, fails or is stopped, when a standby host is woken or powered off, and when a repository is almost full (90% by default). Choose the events in **Settings**, and opt single profiles out. Tokens and passwords are stored encrypted. The message carries run statistics: total source size and files, files transferred and deleted, data sent, speed, duration and the free space left on the destination.
* **Schedules**: besides fixed intervals, run on a calendar: every day, on chosen weekdays (for example every Saturday at 03:00), every N days, monthly, or with a cron expression. Times use the container time zone (`TZ`). A live preview shows the next runs.
* **History**: every run, scheduled or manual, with its result, duration and full output.
* **Power-off over SSH**: the shutdown command can use a key, or `sshpass -e ssh ...` with a saved password (kept encrypted, passed in the environment, never in the command line or logs).
* **Look**: icon buttons, collapsible repository cards, a theme that follows the system (or light/dark) and a configurable accent colour.
* **Folder browser**: no typing paths by hand. Browse the Docker host to pick a Local folder, list the shares of an SMB server (or the exports of an NFS server) to pick one, and browse inside any source to choose the From / To folder, with a *New folder* button.
* **Profiles** with five types, each described in the UI before you pick it:

| Type | What happens | Engine |
|---|---|---|
| Incremental | Copies new and changed files. Never deletes anything in the destination. | rsync, rclone |
| Snapshot | Each run creates a dated folder. Unchanged files are hard-linked to the previous snapshot, so only changes use space. Retention keeps the newest snapshot of the last N days, weeks and months. | rsync |
| Sync | The destination becomes an exact copy of the source, deletions included. | rsync, rclone |
| Mirror | Changes on both sides are propagated, including deletions. Conflicts are renamed, not lost. Aborts if more than 50% of files would be deleted. | rclone bisync |
| Archive | Packs the source folder into a dated `.tar.gz` in the destination (for example `Config-files_2026-12-21_030000.tar.gz`). Keeps the newest N, skips the run when nothing changed. Great for configuration files. The source is never changed. | built in |

* **Automatic transfers**: manual, every x minutes (any number), or on a schedule (daily, weekdays, every N days, monthly or cron). Each profile has an on/off switch and shows its next run.
* **Standby NAS**: give a source a MAC address and it is woken (Wake-on-LAN) when a job needs it, then powered off over SSH after the job. The two are independent: a host that is already running is simply used, and the power-off switch, when on, shuts it down after the job either way (unless another running job still needs it).
* **Active transfers** with progress, speed, ETA and a Stop button. **Logs** with filters by level and profile, and the full output of every run.
* Light and dark theme. Optional HTTP basic auth.

### Safety rules

* Profiles that delete files (**Sync, Mirror**) start with a **dry run**. Scheduled runs are skipped until you have run and reviewed it. Changing the source, destination, type, engine, conflict rule, age or excludes asks for a new dry run.
* A NAS that was already running is never powered off. A NAS woken by a job stays on while another job still uses it.
* Snapshots are written to a `.partial-*` folder and renamed only when complete.

## Quick start

You need Docker on the machine that will run the jobs (a NAS, a mini PC or a server).

```bash
mkdir backup-orchestrator && cd backup-orchestrator
curl -fsSLO https://raw.githubusercontent.com/romeolazar/backup-orchestrator/main/docker-compose.yml
docker compose up -d
# open http://<host-ip>:8787
```

Or without compose:

```bash
docker run -d --name backup-orchestrator --restart unless-stopped \
  --network host --cap-add SYS_ADMIN --cap-add DAC_READ_SEARCH --security-opt apparmor:unconfined --device /dev/fuse \
  -e TZ=Europe/Bucharest -v "$PWD/data:/data" \
  romeolazar/backup-orchestrator:latest
```

Images are published for `linux/amd64` and `linux/arm64`.

### Why these container settings

| Setting | Reason |
|---|---|
| `--cap-add SYS_ADMIN` and `DAC_READ_SEARCH` | Needed to mount SMB (cifs) and NFS shares inside the container. |
| `--device /dev/fuse` | Needed only for SFTP repositories (sshfs). |
| `network_mode: host` | Lets the Wake-on-LAN broadcast reach your LAN, and keeps NFS simple. The UI is then on port 8787 of the host (change it with `BO_PORT`). |
| `./data:/data` | Config, encryption key, run history, logs and rclone bisync state. **Back this folder up.** |
| Extra `-v` bind mounts | Host folders you want as **Local** sources, for example `/volume1/usb-backup:/host/usb-backup`. |

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `TZ` | `UTC` | Time zone for schedules and logs, for example `Europe/Bucharest` |
| `BO_PORT` | `8787` | Web UI port |
| `BO_USER`, `BO_PASSWORD` | unset | Enable HTTP basic auth for the UI and API |
| `BO_MAX_PARALLEL` | `2` | Jobs running at the same time |
| `TZ` | `UTC` | Time zone for logs and snapshot names |

## First steps

1. **+ Add Source** for each NAS: choose SMB, NFS or Local, then **Test connection**.
2. For a standby NAS turn on *Wake-on-LAN*, enter its MAC and broadcast address, and optionally *Power off after the job*.
3. **+ New profile**: pick a type (read its description), pick From and To (use *Browse…* to choose the folders), choose the engine and how often to transfer.
4. Run **Dry run** first, read the output (click the *Last run* badge), then **Run now**.

### Powering off a NAS over SSH

The power-off step runs a command you provide. In the source dialog click *Show SSH public key*, add that key to
`authorized_keys` of a user on the NAS that may power it off, and use a command like:

```
ssh -i /data/ssh/id_ed25519 -o StrictHostKeyChecking=accept-new admin@10.0.10.20 'sudo poweroff'
```

### Notes for UGREEN (UGOS)

Run it from the UGOS Docker app or over SSH with `docker compose up -d`. Use the host's IP for the UI.
Enable Wake-on-LAN in the standby NAS firmware/BIOS (usually under power options) and use a wired connection.
The app does not call any UGOS API, so it works the same on other NAS brands and on plain Linux.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Unable to apply new capability set` when mounting SMB | Add `--cap-add DAC_READ_SEARCH` besides `SYS_ADMIN`. |
| *Browse* shows no NFS exports | NFSv4-only servers often do not allow listing exports. Type the path (for NFSv4 usually `/` or the export name). |
| NFSv3 mount hangs or fails | Add `nolock` to *Mount options*, or use NFS 4.x. |
| Snapshots copy everything every time | The destination does not support hard links (some SMB servers). Use a local disk, NFS, or SMB on Samba/ext4/btrfs. |
| NAS does not wake up | Check Wake-on-LAN in its firmware, the MAC, and that the broadcast address matches your subnet (for example `192.168.1.255`). Docker Desktop on Mac/Windows cannot send broadcasts to the LAN. |
| Scheduled run is skipped | The profile deletes files and still needs its first dry run. |

## Build from source

```bash
git clone https://github.com/romeolazar/backup-orchestrator.git && cd backup-orchestrator
docker compose up -d --build                         # Linux host with host networking
docker compose -f docker-compose.dev.yml up --build  # Docker Desktop on a Mac: http://localhost:8787
```

Run the tests (real rsync and rclone on local folders, retention, validation, Wake-on-LAN flow with a faked network):

```bash
docker build -t backup-orchestrator:dev .
docker run --rm -e BO_DATA=/tmp/bo backup-orchestrator:dev \
  sh -c "pip install -q pytest && cd /srv && python -m pytest -q tests"
```

Publish a multi-arch image (maintainers): `docker login`, then `scripts/publish.sh`.

## Status and limits

* Tested in Docker: every profile type on local folders, SMB 3.0 against Samba, NFS 4.2 against a Linux NFS server, snapshots on both, Stop, and both themes.
* **Not tested on real hardware yet**: Wake-on-LAN to a physical NAS and shutdown over SSH.
* No bandwidth limit, no webhook notifications yet. Do not expose the UI to the internet.

## License

MIT, see [LICENSE](LICENSE).

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for what changed in each release.
