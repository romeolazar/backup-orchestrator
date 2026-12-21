# Changelog

## 0.4.2

**Repositories**
- Repositories are now a searchable table: name with a type icon, type, address, power, usage and status, with search, status and type filters. **Add repository** moved next to the filters.
- **SFTP repositories**: sign in with a password or with the app's own SSH key. They are mounted with sshfs.
- Optional **Group** field. Repositories of the same machine (same address, or same group) stay together, and a host is powered off only when no running job uses any share on it.
- Type names are shortened to SMB, NFS, SFTP and LOCAL.

**Profiles**
- Type names are shorter: Incremental, Snapshot, Sync, Mirror (and Archive).
- The **Run** choice is simpler: Manual, Every x minutes (any number) or Schedule. Profiles that used 5, 15, 30, 60 or 120 minutes open as "Every x minutes" with their value.
- **Last run** shows only the age (`5m ago`, `1h ago`, `3d ago`, `3mo ago`). A successful run is plain text, warnings are yellow and failures are red.

**Look**
- The whole interface uses JetBrains Mono, with consistent search, filters and table headers.

**Upgrade notes**
- SFTP needs the FUSE device. Add this to your compose file (it is already in the ones in this repository), then `docker compose pull && docker compose up -d`:
  ```yaml
  devices:
    - /dev/fuse:/dev/fuse
  ```
  SMB, NFS and local folders do not need it.
- Do a hard refresh in the browser after updating.

## 0.4.1

- NFSv3 mounts get `nolock` by default, because a container has no `rpc.statd`. This fixes "rpc.statd is not running" on NFSv3 exports.
- The **Power off after the job** switch is independent of Wake-on-LAN: a host that was already running is simply used, and it is shut down after the job whenever the switch is on (unless another running job still needs it).
- Dry-run notifications say "Would transfer / Would delete / Would send" and leave out the speed.

## 0.4.0

- Calendar schedules (daily, chosen weekdays, every N days, monthly, cron) with a live preview of the next runs.
- History of every run with its full output.
- **Archive** type (replaces Move): dated `tar.gz` files with retention, skipped when nothing changed.
- Run statistics and free space on the destination in Telegram and e-mail messages.
- `sshpass` support for the power-off command, password stored encrypted.
- Settings in Appearance and Notifications groups, an app icon that follows the accent colour, default port 8787.
