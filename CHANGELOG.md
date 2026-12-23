# Changelog

## 0.4.10

**Usage bar**
- **Traffic-light usage bars on** (Settings → Appearance): green below 70%, yellow from 70%, red from 90%.
- **Off**: the bars use the accent colour only, however full the repository is. The "almost full" notification still applies.

**Appearance**
- The **Neutral app title** switch is gone; the title always takes the accent colour.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.
- If you had the usage bar switch on, it stays on.

## 0.4.9

**Usage bar**
- The bar is **yellow from 70%** and **red from 90%** used. These levels are only visual; the "repository is almost full" notification keeps its own limit (90% by default) in **Settings → Notifications**.
- The switch in **Settings → Appearance** is now **Traffic-light usage bars**: below 70% the bar is **green** instead of the accent colour. If you had "Neutral usage bars" on, the bars turn from grey to green.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.

## 0.4.8

**E-mail**
- A banner in the colour of the status, with the logo, **Backup Orchestrator** and the event (for example "Finished successfully · dry run").
- The app's font, **JetBrains Mono**. Apple Mail loads it from Google Fonts; Gmail and Outlook show a monospace font from your system.

**Usage bar**
- Almost full is now **yellow**, and 95% and above **red**, so the warning no longer looks like an orange accent.
- New switch **Neutral usage bars** in **Settings → Appearance**: the bar stays grey instead of taking the accent colour.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.

## 0.4.7

**Repository almost full**
- A new alert (Telegram, e-mail and the log) when a repository is used above **90%**, and once more at 95%. Change the limit or set it to 0 in **Settings → Notifications**. Space is checked when a repository is mounted or tested and after each transfer; the usage bar in the table turns amber, then red.

**Vanished files**
- A "file has vanished" warning now names the files.
- Over SMB, a name with characters SMB does not allow (such as `?` or `:`, or a trailing space or dot) shows up as a short name like `D53DFX~Q` and is **not copied**. The run now says so under "Needs manual action": rename the file, or connect that server with SFTP or NFS.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser.
- To use SFTP repositories the container needs `devices: ["/dev/fuse:/dev/fuse"]`, which the compose files include. Add it if your copy is older.

## 0.4.6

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

## 0.4.5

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

## 0.4.4

**Profiles**
- The profile dialog now shows the **exact command** that will run (rsync, rclone or the archive description), with repository names instead of internal paths, a Copy button and an info bubble. It updates as you change the type, folders, excludes or engine, and notes what `--delete` or `--remove-source-files` will do. A dry run is the same command with `--dry-run`.
- Every run writes the command it executed to the **Logs** (`Command: ...`).
- **Exclude patterns:** new profiles start with common junk excluded: NAS recycle bins and snapshots (`#recycle`, `@eaDir`, `#snapshot`), macOS files (`.DS_Store`, `._*`, `.Spotlight-V100` and others) and Windows files (`Thumbs.db`, `desktop.ini`, `$RECYCLE.BIN`, `System Volume Information`). In existing profiles, the button **Add common system files** adds the ones that are missing.

**Upgrade notes**
- `docker compose pull && docker compose up -d`, then a hard refresh in the browser. Existing profiles keep their excludes as they are.

## 0.4.3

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
