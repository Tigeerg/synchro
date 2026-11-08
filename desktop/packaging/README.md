# Synchro desktop agent — packaging

Reference autostart templates for the Step 3 agent. Replace `REPLACE_WITH_DEVICE_KEY`
with the one-time key from Settings → Devices, and adjust the allowlist/root paths.

## Windows (Task Scheduler)

```powershell
# Put synchro-agent.exe into %LOCALAPPDATA%\Synchro\
schtasks /Create /TN "Synchro Agent" /XML "synchro-agent-task.xml" /F
schtasks /Run /TN "Synchro Agent"
```

The task starts at logon, runs with normal user rights, restarts on failure.

## Linux (systemd user unit)

```bash
install -Dm755 target/release/synchro-agent ~/.local/bin/synchro-agent
mkdir -p ~/.config/systemd/user
cp synchro-agent.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now synchro-agent
systemctl --user status synchro-agent
```

Logs: `journalctl --user -u synchro-agent -f`.

## Security notes

- The agent only runs commands from `--allow-command`; no shell is used.
- `--root` bounds the working directory; `cwd` outside it is rejected.
- Child processes get a minimal environment (`PATH`, `HOME`/`USERPROFILE`, `LANG`).
- The “stop” control is a flag file (`agent-stop.flag`); the desktop window creates it.
- Revoke the device in Settings to cut access immediately.
