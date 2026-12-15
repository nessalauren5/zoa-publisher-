# Local n8n on macOS

Run these commands from `~/zoa-publisher-/n8n`. The final hyphen is part of the repository name.

```sh
make sleep
make wake
make status
```

Open http://localhost:5678 after wake. Sleep checks for active executions and sandbox jobs, stops the stack, then creates and verifies a cold backup. Avoid scheduling work during shutdown. If backup fails after a running stack stops, the script attempts to restart it. Allow a few minutes and at least 10 GiB free for temporary copies with this dataset. A stopped stack releases container memory. Docker Desktop may retain VM memory.

| Command | Behavior |
| --- | --- |
| make start / make wake | Launch Docker Desktop if needed, start existing containers in order, check readiness, search, engine and runner logs |
| make stop | Stop services with a 120 second grace period, without a backup |
| make restart | Stop and start |
| make status | Show service states and current CPU and RAM |
| make logs | Show recent service events filtered to safe keywords. Use `make logs SERVICE=n8n RAW=1` to follow private raw logs in your own terminal |
| make backup | Cold snapshot with downtime, returning a running stack to service |
| make sleep | Cold snapshot and leave stopped |
| make deep-sleep | Sleep, then quit Docker Desktop if there are no running containers or active Desktop builds and Swarm and Kubernetes are disabled. Leave Docker open if a check fails |
| make export | Write sanitized node types and numeric edges to workflows/structure.json. These graphs omit names, values, code, identifiers and credentials and cannot be imported |
| make verify BACKUP=backups/FILE.gcm | Check the encrypted archive checksum and recovery Compose configuration, then extract all five volumes into disposable, network-disabled containers. Validate CLI workflow and decrypted credential counts without activating workflows |
| make restore BACKUP=backups/FILE.gcm | Fresh machine only. Requires typed confirmation, prepares stopped containers |

Use Docker Desktop for Apple silicon, macOS command line tools with Python 3.9+, make, and Node.js 18+ on PATH. This Mac also has a bundled Node fallback in ChatGPT.app. Commands use local Docker Desktop and may launch it even for status. Use a trusted shell without exported Compose or n8n overrides.

## What is preserved

Project n8n uses n8n_default, port 5678 and the original containers. n8n and task runners use 3.5.6, sandbox services use 1.8.1. SearXNG uses the installed latest build. Recovery selects exact registry digests from the authenticated manifest (the first cold snapshot records matching image IDs). No routine command pulls or upgrades images. The certificate initializer is a completed one-shot and is skipped during wake.

The n8n-data volume contains SQLite database.sqlite and sidecars, workflow and execution records, credentials, config with the n8n key, nodes, storage and local files. Other volumes hold sandbox TLS, nested Docker storage, search settings and cache. The archive includes all five, .env, Compose, search YAML and original local workflow JSONs in legacy.tar. Existing containers keep their original ~/n8n/searxng-settings.yml bind. Keep ~/n8n intact and both configuration copies identical. Editing the repository alone does not reconfigure existing containers. Avoid Compose recreation or cleanup because three volumes are anonymous.

Google Sheets documents, Anthropic, Blotato, remote MCP and HTTP services, external webhooks and provider accounts are outside Docker. Export provider data separately and preserve account access, OAuth registration and callback configuration. Review endpoints before switching hosts. API availability and authorization are separate from successful local decryption.

## Backup policy

Archives use UTC names, AES-256-GCM, a private random key at ~/.n8n-recovery/key and a separate SHA-256 file. Each backup decrypts a copy, checks the embedded SHA-256 manifest and runs SQLite integrity_check. Temporary plaintext exists in private folders during processing. Use FileVault and avoid syncing the working tree. Initial live backup uses online.sqlite for a consistent database but other live files could change. Prefer the cold archive. Initial staging copies are in ~/n8n-recovery-stage/backups.

Default KEEP=0 keeps everything. Set e.g. `make sleep KEEP=7` to delete older timestamped cold archives and their checksum files in backups after success. Live and staging copies are excluded. Confirm off-device recovery before enabling deletion.

Copy finished cold .gcm and .sha256 pairs to an encrypted external disk or private remote storage. Copy the Makefile, scripts, README, Compose and search YAML separately. Preserve the 32-byte key separately in a secure vault or second encrypted device. Never put the key in Git or beside the archive. Losing it prevents recovery. Verify the transferred pair from its folder with `shasum -a 256 -c FILE.sha256`. Periodically test make verify on the original host. Registry access is needed for fresh recovery. For offline insurance also preserve Docker image exports for the exact recorded builds.

Git uses a narrow allowlist. Keep raw workflows in `workflows/private/`, which backups include and Git ignores. The modified raw pipeline JSON was moved there byte-for-byte. Git shows a deletion at its former tracked path until that deletion is committed. Older versions remain in Git history. Review staged files before committing. Never force-add secrets or raw exports.

## Fresh-machine recovery

1. Use an empty local Docker Desktop project on compatible Apple silicon. Keep production untouched. Copy the management files and matching YAML files to a clean n8n directory without .env, restore.yml or legacy.tar. Place the cold archive and checksum in backups/. Restore the key to ~/.n8n-recovery/key with directory mode 700 and file mode 600, or supply KEY_FILE as an absolute path.
2. Run `make restore BACKUP=backups/20261215T192555Z-cold.gcm`, substituting the archive you selected. Type RESTORE only on the intended host. The script checks the external checksum, authenticates the archive, checks contents and SQLite, pulls exact images, populates new named volumes, recovers .env and legacy.tar, writes a private restore.yml and creates stopped containers. The legacy JSON archive is for reference. Do not import duplicates.
3. Run `make verify BACKUP=backups/20261215T192555Z-cold.gcm` using that same filename. Never start two copies with live schedules. When the original is offline, run `make wake`, then `make status`. Check workflows and credentials in the editor and test integrations deliberately. To roll back, stop the replacement before waking the original.
4. A failed restore may leave partial volumes. Inspect them and retry on a clean host. No in-place overwrite or automated volume deletion is provided.
