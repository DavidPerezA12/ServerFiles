# The mini's settings

The existing deployment is recorded in [MINI_PROFILE.md](MINI_PROFILE.md).
Keep that profile aligned with the Mac. The installation templates below
must not trigger a migration of working services or local configuration.

What has to be turned on for the mini to work unattended: after a restart or a
power cut it has to log in, open its apps and start its services without
anyone at the screen. Most of it is manual, in System Settings or in each app.

## macOS

| Setting | Where | Value |
|---|---|---|
| Automatic login | Users & Groups → Automatically log in as | Your account (`id -un`) |
| FileVault | Privacy & Security → FileVault | Off (automatic login needs it off) |
| Remote Login (SSH) | General → Sharing → Remote Login | On |
| Prevent sleep | Energy → Prevent automatic sleeping when the display is off | On |
| Start after a power failure | Energy → Start up automatically after a power failure | On |
| Wake for network access | Energy → Wake for network access | On |

Check them over SSH:

```sh
defaults read /Library/Preferences/com.apple.loginwindow autoLoginUser   # your account
fdesetup status                                                          # Off
pmset -g custom | grep -E ' sleep|autorestart|womp'   # sleep 0, autorestart 1, womp 1
```

The macOS firewall is off. That's why everything binds to `127.0.0.1` and
goes out through Tailscale; keep it that way for anything new.

## Open at login

General → Login Items → Open at Login:

- **Amphetamine**: keeps the mini awake. In its settings: start a session at
  launch, default duration **Indefinitely**, hide the Dock icon.
- Raycast, Magnet, Macs Fan Control and Google Drive.

List them over SSH:

```sh
osascript -e 'tell application "System Events" to get the path of every login item'
```

A `missing value` in that list is an item whose app is gone; remove it and
add the right one.

## Apps

Development tools are selected with the user according to
[DEVELOPMENT.md](DEVELOPMENT.md), including whether Android or iOS builds,
emulators, databases and containers should run here. Do not copy the
MacBook's entire app list. Wispr Flow stays on the MacBook client and is
excluded from this mini's setup, as is AlDente.

- **Tailscale**: logged in, "Start on log in" on, Tailscale DNS on. It's the
  app's own setting, not a login item.
- **Jump Desktop Connect**: signed in to the Jump account, with Screen
  Recording and Accessibility allowed in Privacy & Security. It starts at boot
  by itself (its LaunchDaemon), before anyone logs in.
- **T3 Code**: runs as the background service `com.t3tools.t3code.service`
  (`t3 up`), with T3 Connect on and the same account as the MacBook and the
  iPad. It starts at login, so it relies on automatic login. Don't install the
  desktop app here: it needs the same `~/.t3` data and stops with
  `ServerAlreadyRunningError`. The `t3` command is `~/.local/bin/t3`. If
  `t3 service restart` fails with exit code 5 (seen with t3 0.1.6 on macOS
  15.7.5), use `launchctl kickstart -k gui/$(id -u)/com.t3tools.t3code.service`.
- **VS Code Remote Tunnel**: named `mac-mini`, installed as a service with
  `code tunnel service install` and signed in with the same account as
  vscode.dev on the iPad. It runs as the LaunchAgent
  `com.visualstudio.code.tunnel`.
- **CLIProxyAPI**: `brew "cliproxyapi"`, started with
  `brew services start cliproxyapi`. It serves the Claude, Codex and
  Antigravity subscriptions as an OpenAI-compatible API, and its management
  panel, to every device in the tailnet. Moved here from the MacBook on
  16 December 2026 so it no longer depends on the MacBook being awake.
  - `/opt/homebrew/etc/cliproxyapi.conf` (mode `600`): the config, with the
    API keys and the management key. `server.host` stays `127.0.0.1`; never
    `0.0.0.0`. `disable-auto-update-panel: true`, so the panel is never
    replaced from GitHub.
  - `~/.cli-proxy-api/`: the account logins (files `600`). Keep only one
    running copy of the proxy: two copies with the same logins refresh the
    same tokens and log each other out.
  - `/opt/homebrew/etc/static/management.html`: the panel. It is the user's
    own build of `Cli-Proxy-API-Management-Center` (branch `mis-cambios`).
    Since 21 December 2026 its source lives only on this mini, in
    `~/Developer/Cli-Proxy-API-Management-Center` (backup: the private repo
    `DavidPerezA12/Cli-Proxy-API-Management-Center`, remote `mio`), and is
    built and deployed here with `bun`, as its `AGENTS.local.md` says. Do
    not clone it onto the MacBook to build it. The factory original is
    kept as `management.html.fabrica-*`. The file is read per request, so a
    new copy needs no restart.
  - Restart: `brew services restart cliproxyapi`. Nothing of this lives in
    the repo.

## What starts on its own

User LaunchAgents start at login, which is why automatic login matters:

| LaunchAgent | What | Where it's documented |
|---|---|---|
| `sh.brew.netdata` | Netdata | [MONITORING.md](MONITORING.md) |
| `local.serverfiles.panel` | The `Stats` panel | [MONITORING.md](MONITORING.md) |
| `local.serverfiles.maquinas` | The all-machines page | [MONITORING.md](MONITORING.md#all-machines-on-one-page) |
| `com.visualstudio.code.tunnel` | VS Code Remote Tunnel | Above |
| `sh.brew.cliproxyapi` | CLIProxyAPI | Above |

Older installs use `local.david.netdata-dashboard` for Stats. Inspect the
actual label before checking or restarting it; keep a single panel agent
and follow [MONITORING.md](MONITORING.md) for the detection command.

Other LaunchAgents (your own servers, for example) belong in this table too.
List yours with `launchctl list | grep -v com.apple`.

## Tailscale Serve on the mini

| Port | Goes to | Who reaches it |
|---|---|---|
| 19999 `/` | Netdata (`127.0.0.1:19999`) | Tailnet only |
| 19999 `/mini` | The `Stats` panel (`127.0.0.1:20000`) | Tailnet only |
| 19999 `/maquinas` | The all-machines page (`127.0.0.1:20010`) | Tailnet only |
| 8317 `/` | CLIProxyAPI (`127.0.0.1:8317`); panel at `/management.html` | Tailnet only |

Other projects may already own routes (Funnel included). Before adding one, read `tailscale serve status` and use another port.
Never run `tailscale serve reset`.
These are reference routes, not proof of the installed endpoints. Inspect
their actual ports, paths and privacy and hand over the real links following
[CONNECTIONS.md](CONNECTIONS.md).

## After a restart

Check from the MacBook, without touching the mini:

1. `ssh macmini` connects.
2. T3 Code shows the mini's environment.
3. Jump Desktop shows its desktop.
4. The `Stats` bookmark loads.
5. Run [`scripts/verify.sh`](../scripts/verify.sh) over SSH; it checks the
   settings and services above without changing anything.
