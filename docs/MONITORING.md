# Monitoring

A Mac can run Netdata and a one-page panel built on top of it, to see at a
glance how it's doing from a Mac or the iPad: CPU and per-core activity, GPU,
memory pressure and swap, temperatures, the fan, power, network, the SSD's
health and the apps using the most. Both are free, have no Netdata Cloud
account and are only reachable inside the tailnet.

| What | Where it listens | Tailnet address |
|---|---|---|
| Netdata | `127.0.0.1:19999` | `https://<mini>.<tailnet>.ts.net:19999/` |
| Panel | `127.0.0.1:20000` | `https://<mini>.<tailnet>.ts.net:19999/mini/` |
| Optional legacy IP fallback | `<tailscale-ip>:8088` | `http://<tailscale-ip>:8088/mini/` |

The IP route is an optional legacy fallback for clients without Tailscale DNS.
It answers only Tailscale addresses. New installations leave it disabled
(`PANEL_TAILNET_FALLBACK=0`) and use loopback listeners with HTTPS Serve.

Cost on the reference mini (M1, 8 GB): about 120 MB of RAM and under 1 % of
the CPU in total.

## Files

- [`monitoring/netdata.conf`](../monitoring/netdata.conf): Netdata on loopback
  only, without statsd or powermetrics.
- [`monitoring/panel/`](../monitoring/panel/):
  - `server.py`: joins Netdata, macmon, smartctl and macOS readings, keeps
    24 h of confirmed samples in `samples.sqlite3` (SQLite WAL) and serves
    the page. Legacy JSONL is imported once without deleting the original.
  - `index.html`: the page, in one file.
  - `mac-sensors.m`: a read-only reader for the HID temperatures, the SMC fan
    and macOS's thermal state.
  - The icons, and the LaunchAgent template.

## Install

1. Packages, from this repo's `Brewfile` (Python is the one `server.py`
   expects in `/opt/homebrew/bin`):

   ```sh
   brew bundle --file Brewfile
   ```

2. Netdata. Back up the existing config first. The repo's copy has a
   `__USER__` placeholder that is replaced with your account:

   ```sh
   cp /opt/homebrew/etc/netdata/netdata.conf ~/netdata.conf.before
   sed "s#__USER__#$(id -un)#" monitoring/netdata.conf \
     > /opt/homebrew/etc/netdata/netdata.conf
   touch /opt/homebrew/etc/netdata/.opt-out-from-anonymous-statistics
   brew services start netdata
   ```

3. The panel. LaunchAgents can't read `~/Documents`, `~/Desktop` or
   `~/Downloads`, so it runs from Application Support:

   Before installing, inspect the loaded agents. Existing setups may use
   `local.david.netdata-dashboard` rather than `local.serverfiles.panel`.
   Keep one agent only; agree on a migration before installing another
   label for the same port. The commands below are for a new installation.

   ```sh
   PANEL="$HOME/Library/Application Support/PanelMacMini"
   mkdir -p "$PANEL" ~/Library/LaunchAgents
   cp -R monitoring/panel/. "$PANEL/"
   clang -O2 -fobjc-arc -framework Foundation -framework IOKit \
     "$PANEL/mac-sensors.m" -o "$PANEL/mac-sensors"
   sed "s#__PANEL_DIR__#$PANEL#g" "$PANEL/local.serverfiles.panel.plist" \
     > ~/Library/LaunchAgents/local.serverfiles.panel.plist
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.serverfiles.panel.plist
   ```

4. Tailscale Serve. First read `tailscale status --json` (`BackendState`
   must be `Running`) and `tailscale serve status`, and keep every
   existing mapping; never run `tailscale serve reset`. These add port 19999
   only, inside the tailnet, without Funnel:

   ```sh
   tailscale serve --bg --https=19999 http://127.0.0.1:19999
   tailscale serve --bg --https=19999 --set-path=/mini http://127.0.0.1:20000
   ```

   These examples assume the routes are free or already belong to these
   services. An occupied port/path must not be overwritten. A different
   existing port means different client URLs; return those actual URLs
   using [CONNECTIONS.md](CONNECTIONS.md). Do not enable Funnel for monitoring.

## Use the same panel on a MacBook

The panel source was aligned with the active reference installation on
2026-10-29, including SQLite recording status and truthful missing-data
handling. It detects the current host, chip, CPU/GPU cores, RAM and macOS;
the page title and Home Screen name follow that host. It never copies
another Mac's measurements or history.

Use the installation steps above with the matching machine-local profile:

| Setting | Mac mini reference | MacBook profile |
|---|---|---|
| Runtime folder | `~/Library/Application Support/PanelMacMini` | `~/Library/Application Support/PanelMacBook` |
| LaunchAgent label | One existing panel agent, or `local.serverfiles.panel` for a new install | `local.serverfiles.panel` |
| `EnvironmentVariables.PANEL_PATH` in the installed plist | `/mini` | `/macbook` |
| `EnvironmentVariables.PANEL_TAILNET_FALLBACK` | `0` for new installs; `1` only for an explicitly selected legacy fallback | `0` |
| Local listener | `127.0.0.1:20000` | `127.0.0.1:20000` |
| Private HTTPS origin | The owning Mac's Serve hostname, port 19999 | The owning Mac's Serve hostname, port 19999 |
| Serve panel route | `/mini` | `/macbook` |

Keep the template's label and replace `__PANEL_DIR__` with the actual runtime
folder. For the MacBook, set `PANEL_PATH` to `/macbook` in the rendered plist
before bootstrapping it. Add the `/macbook` Serve route only after checking
that port/path is available, retaining the separate `/` route to Netdata.
A single label is intentional: do not install two panel agents on one Mac.

The M1 Pro exposes aggregate CPU/GPU temperatures through macmon rather than
the mini's named HID cluster sensors. Those aggregates are labelled as CPU
or GPU averages; unavailable per-cluster temperatures stay absent. When
Mac reports two fans, both RPM readings come from the same SMC read and the
second fan has its own history. CPU/GPU power remains an estimate from
macOS/macmon.

On a Mac with a battery the panel also shows:

- **Battery**: charge, charger or remaining time, battery temperature and the
  power flowing in or out, with a 24 h charge history. Health (Apple's maximum
  capacity, cycles and condition) sits in the bottom facts row.
- **Measured power**: the whole-Mac figure is the battery gauge's one-minute
  average of its system-load accumulator, labelled "Medido". macmon's SMC
  system power is not shown there: on the M1 Pro it read about 30 W while the
  adapter was delivering 15 W with the battery idle.
- **Rest periods**: the sampler compares wall time with `CLOCK_UPTIME_RAW`,
  which stops while the Mac sleeps. Those gaps are drawn as "En reposo" bands
  instead of looking like lost data.

The GPU-temperature tile gives way to the battery tile; the GPU temperature
stays in the CPU temperature and GPU tiles. Macs without a battery are unchanged.

The Netdata config sends service/collector/health logs to macOS syslog and
disables repetitive API access logging. The telemetry opt-out file is created
before starting the service. Existing configs must be backed up before applying
the template. No cloud account or root-only powermetrics service is required.

This profile does not change laptop power settings, FileVault, login policy,
or lid behavior. Services need the Mac awake and a logged-in user session;
recovery after a restart must be tested separately.

## All machines on one page

[`monitoring/maquinas/`](../monitoring/maquinas/) is a separate, smaller page
with every machine at a glance: CPU and GPU load, memory, disk, CPU/GPU temperature, and
which projects and machines are working on which. It runs on the always-on Mac
and does not need Netdata or the panel above.

- While the page is open, `server.py` keeps one SSH session per machine, sends
  `lector.py` through stdin and serves the last reading on `127.0.0.1:20010`.
  Nothing is installed on the other machines. A machine that is asleep or off
  (or offline in Tailscale) shows as *Desconectada* and is retried every 30 s;
  it is never woken. A machine that is online or local whose SSH/reader fails
  shows as *No responde*, separate from a connection error to the panel itself.
- Two minutes after the page is closed or hidden, every session is closed and the
  other machines run nothing. Opening it again takes a few seconds to fill in.
  There is therefore no history.
- The other machines need key-based SSH from this Mac and Python: Homebrew's on
  a Mac (plus `macmon` on Apple Silicon; an Intel Mac needs nothing else), `python` on the PATH on Windows. On Windows, CPU
  temperature and everything about the GPU come from LibreHardwareMonitor in
  `%USERPROFILE%\Herramientas\LibreHardwareMonitor` and need an administrator
  account over SSH. On Linux, plain `python3` is enough: everything comes from
  `/proc` and `/sys`. GPU load and temperature are those of the card that drives
  the screen, and only AMD's driver reports them; with Intel graphics the page
  says *sin dato*.
- Work comes from T3 Code's local database, opened read-only: active threads,
  their project and the environment that delegated them. A thread whose agent
  ended its turn but goes on when a background task does counts too, marked *en
  espera*; a command nobody awaits, such as a dev server, does not. It is T3's internal
  format, so a T3 update can break it; the page then says the threads cannot be
  read instead of showing zero.

The drawing on top joins each project with the machines working on it. A solid box is
working, a dashed one is waiting, a plain one is free, and those that are off are not drawn;
lines are solid or dashed for the same reason. Below, the
machines go in one row per state (working, waiting, free, off), in the order of
`maquinas.json`; those that are on have a card, whose threads unfold by the machine
that started them. Color means a problem, also named in the headline:
memory or disk from 90 % (red from 96 %), and temperatures from `aviso` and `critico`.

Install it on the Mac that will serve it:

```sh
DIR="$HOME/Library/Application Support/PanelMaquinas"
mkdir -p "$DIR" ~/Library/LaunchAgents
cp monitoring/maquinas/{server.py,lector.py,index.html} "$DIR/"
[ -e "$DIR/maquinas.json" ] || cp monitoring/maquinas/maquinas.example.json "$DIR/maquinas.json"
```

Edit `$DIR/maquinas.json` with the real machines before starting the service:

```sh
DIR="$HOME/Library/Application Support/PanelMaquinas"
sed "s#__PANEL_DIR__#$DIR#g" monitoring/maquinas/local.serverfiles.maquinas.plist \
  > ~/Library/LaunchAgents/local.serverfiles.maquinas.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.serverfiles.maquinas.plist
tailscale serve --bg --https=19999 --set-path=/maquinas http://127.0.0.1:20010
```

`maquinas.json` holds real SSH destinations and stays out of git. `"ssh": null`
is the Mac that serves the page. The page has no password: anyone in the tailnet
can read it, thread titles included. Never expose it with Funnel.

To update, copy the changed files to that folder again. After a change to
`server.py`, `lector.py` or `maquinas.json`, run
`launchctl kickstart -k gui/$(id -u)/local.serverfiles.maquinas`. To remove it:
`tailscale serve --https=19999 --set-path=/maquinas off`, `launchctl bootout
gui/$(id -u)/local.serverfiles.maquinas`, then delete the plist and the folder.
Turning off the whole 19999 port would remove this page too.
Connection problems are logged once in `server-error.log`, in that folder. SSH
sessions between machines over IPv6 are not detected.
Check changes with `python3 tests/test_maquinas.py`.

## Check it

On the mini:

```sh
brew services info netdata
launchctl list | grep -E 'local\.(serverfiles\.panel|david\.netdata-dashboard)$'
curl -s http://127.0.0.1:19999/api/v1/info | head -c 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:20000/mini/
```

From a Mac or the iPad, with Tailscale on, open the panel's tailnet address.
The values should change every 5 seconds. Save it as a bookmark named `Stats`
on each client (dotfiles' `docs/MACOS_SETUP.md`, and [IPAD.md](IPAD.md)).
If the name does not resolve, first check that both Tailscale backends are
Running, then inspect Use Tailscale DNS on the client and its actual peer
DNSName. Diagnose competing VPN/DNS settings on the failing client before
changing them. Host-local HTTP checks do not verify the client route.

Netdata's welcome page offers to sign in; **Skip and use the dashboard
anonymously** is enough.

## Limits

- No per-core data in Netdata on macOS; the panel gets it from macmon.
- Exact thermal pressure needs `powermetrics` as root, so it's off. The panel
  shows macOS's own thermal state instead.
- The total power is macmon's SMC estimate, not an outlet measurement.
- Both services start at login, not at boot. After a restart they need the
  user's session, like the rest of the mini's LaunchAgents.
- Neither one controls the fan or runs stress tests.

## Update the panel

Edit the files here and copy them to the mini. A change to `index.html` shows
on reload; a change to `server.py` needs a restart. Detect the single installed
label first; this supports both the current template and the older setup:

```sh
if PANEL_LABEL=$(launchctl list | awk '
  $3 == "local.serverfiles.panel" || $3 == "local.david.netdata-dashboard" {
    count++; label=$3
  }
  END { if (count != 1) exit 1; print label }'); then
  launchctl kickstart -k "gui/$(id -u)/$PANEL_LABEL"
else
  echo "Expected one panel LaunchAgent; inspect missing or duplicate agents."
fi
```

If something fails, read `server-error.log` in the panel's folder.

## Remove it

Inspect the installed label and existing Serve routes first. The example is
for the new template label and a monitoring-only port 19999. Do not turn off
the whole port if another service owns a route on it; remove only the
monitoring mappings and use the actual agent label/file.

```sh
tailscale serve --https=19999 off
launchctl bootout gui/$(id -u)/local.serverfiles.panel
rm ~/Library/LaunchAgents/local.serverfiles.panel.plist
rm -r "$HOME/Library/Application Support/PanelMacMini"
brew services stop netdata
```
