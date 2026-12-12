# TickDoctor

A cautious Python CLI for Paper server configuration checks, repeatable MSPT benchmarks, backups, opt-in tuning, and rollback.

## Safety model

- **SIMULATED demo:** `python tickdoctor.py demo` needs no Minecraft, RCON, or server files.
- Real mode talks to Paper over RCON, reads Java RSS with psutil, and benchmarks with the same warm-up/duration before and after each accepted change.
- Every accepted change gets a timestamped backup of the listed config files and configured world folders. Saving is disabled, flushed, copied, and `save-on` is attempted in a `finally` block.
- Each suggestion is presented for explicit `yes` approval. Changes are applied one at a time. A failed start/apply or an average MSPT regression greater than 10% triggers a restore attempt.
- YAML is loaded and written with ruamel.yaml to preserve comments. AI is optional and cannot select keys outside the hard-coded allow-list and numeric ranges. AI receives only allow-listed config values, never RCON credentials, server paths, player IPs, or command output. AI responses are parsed as JSON and validated. No AI-provided command is executed.
- Backups and secrets are excluded by `.gitignore`.

## Setup

1. Use Python 3.10+ and install dependencies:

   ```bash
   cd tickdoctor
   python -m venv .venv
   # Linux/macOS:
   source .venv/bin/activate
   # Windows PowerShell:
   # .venv\\Scripts\\Activate.ps1
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env`. Set `SERVER_DIR`, `RCON_PASSWORD`, and `START_COMMAND`. Keep `.env` private. The start command is tokenized and launched without a shell.
3. Enable RCON in the Paper server's `server.properties` (`enable-rcon=true`, `rcon.port`, `rcon.password`) and allow the local host through your firewall. Restart Paper after changing RCON settings.
4. Ensure the account running TickDoctor can read/write the server directory and can stop/start the server.
5. Run `python tickdoctor.py scan`, then `python tickdoctor.py backup`.

## Commands

- `scan` — config presence, Java RSS, and live RCON metrics.
- `backup` — consistent timestamped config/world backup.
- `bench` — warm-up then sampled TPS/MSPT/RAM summary.
- `optimize` — baseline benchmark, built-in suggestions (or optional AI suggestions), approval, one-at-a-time apply and verification.
- `rollback` — restore the newest backup after confirmation.
- `report` — create `tickdoctor-report.html` with a before/after change table.
- `demo` — fully simulated approval and before/after flow.

Optional AI settings: `AI_BASE_URL` should be the OpenAI-compatible API root (the client appends `/chat/completions`); set `AI_MODEL` and `AI_API_KEY`. Leave them blank for built-in rules.

## Two-minute demo

1. `cd tickdoctor && pip install -r requirements.txt`
2. `python tickdoctor.py demo`
3. Review the clearly labeled **SIMULATED** suggestion and type `yes`.
4. Show the simulated before/after MSPT and `changes.jsonl` entry.
5. Run `python tickdoctor.py report` and open `tickdoctor-report.html`.

No Minecraft server is started or modified during the demo.

## Honest limitations

- Live TPS/MSPT parsing targets Paper's `/tps` and `/mspt` command output; forks/locales with different output formats may need parser adjustments. RCON must be enabled.
- MSPT is sampled at up to five-second intervals; short benchmarks are noisy. Repeat tests under comparable player/load conditions.
- The built-in tuning rules cover a small, conservative set of settings, not every Paper version or plugin. Keys absent from a config are skipped. Verify gameplay after tuning.
- World backups can be large and require enough free disk space. This tool does not prune backups.
- Stop/start orchestration assumes the configured command launches the server in the foreground and that RCON becomes available within `START_WAIT`. A process manager, container, panel, or remote host may need a custom local wrapper.
- If the machine crashes or the process cannot be stopped, no software-only backup can guarantee a consistent world copy. Review backup logs and test restores.
- Automatic rollback is best-effort: a failed restore/start still requires operator intervention.
- This tool is not a substitute for off-host backups, staging tests, monitoring, or an administrator's judgment.
