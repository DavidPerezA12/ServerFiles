"""Read-only reader: prints one JSON line every few seconds about this machine.

server.py sends this file over SSH to `python -`, so nothing is installed on the
other side. Keep it ASCII-only and standard-library-only. A value that cannot be
read is null; it is never guessed. It ends when its output is closed.
"""
import base64
import ctypes
import glob
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time

EVERY = 5
WINDOWS = os.name == 'nt'
LINUX = sys.platform.startswith('linux')
T3 = os.path.join(os.path.expanduser('~'), '.t3', 'userdata')
HIDDEN = {'creationflags': 0x08000000} if WINDOWS else {}
FINISHED = ('completed', 'interrupted', 'failed', 'cancelled', 'rolled_back')

# LibreHardwareMonitor needs administrator rights for the CPU sensor, which an SSH
# session of an administrator has. One bad reading must not end the loop.
SENSORS_PS = r'''
Add-Type -Path (Join-Path $env:USERPROFILE 'Herramientas\LibreHardwareMonitor\LibreHardwareMonitorLib.dll') -ErrorAction Stop
$c = New-Object LibreHardwareMonitor.Hardware.Computer
$c.IsCpuEnabled = $true; $c.IsGpuEnabled = $true; $c.Open()
try {
  while (Get-Process -Id __PID__ -ErrorAction SilentlyContinue) {
    try {
      $r = @{}
      foreach ($h in $c.Hardware) {
        $h.Update()
        $kind = if ($h.HardwareType -eq 'Cpu') { 'cpu' } elseif ($h.HardwareType -like 'Gpu*') { 'gpu' } else { continue }
        $t = @($h.Sensors | Where-Object { $_.SensorType -eq 'Temperature' -and $_.Value -gt 0 -and $_.Name -match 'Tctl|Package|^GPU Core$' })
        if ($t.Count) { $v = [math]::Round($t[0].Value, 1); if (-not $r[$kind] -or $v -gt $r[$kind]) { $r[$kind] = $v } }
        if ($kind -eq 'gpu') {  # with two graphics cards, the busier one
          foreach ($s in $h.Sensors) {
            if ($s.SensorType -eq 'Load' -and $s.Name -eq 'GPU Core' -and $null -ne $s.Value) {
              $v = [math]::Round($s.Value, 1); if ($null -eq $r['gpu_uso'] -or $v -gt $r['gpu_uso']) { $r['gpu_uso'] = $v }
            }
          }
        }
      }
      [Console]::Out.WriteLine(($r | ConvertTo-Json -Compress)); [Console]::Out.Flush()
    } catch {}
    Start-Sleep __EVERY__
  }
} finally { $c.Close() }
'''


def run(*cmd):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=8, **HIDDEN).stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.SubprocessError):
        return ''


class Stream:
    """Keep a helper that prints JSON lines running; restart it if it ends or goes quiet."""

    def __init__(self, command):
        self.command, self.line, self.at = command, {}, 0
        if command:
            threading.Thread(target=self.follow, daemon=True).start()

    def follow(self):
        while True:
            try:
                child = subprocess.Popen(self.command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, **HIDDEN)
            except OSError:
                time.sleep(30)
                continue
            quiet = threading.Timer(60, child.kill)
            quiet.daemon = True
            quiet.start()
            for line in child.stdout:
                quiet.cancel()
                quiet = threading.Timer(60, child.kill)
                quiet.daemon = True
                quiet.start()
                try:
                    self.line, self.at = json.loads(line), time.time()
                except ValueError:
                    pass
            quiet.cancel()
            child.wait()
            time.sleep(10)

    def latest(self):
        return self.line if time.time() - self.at < 30 and isinstance(self.line, dict) else {}


class Windows:
    def __init__(self):
        script = SENSORS_PS.replace('__PID__', str(os.getpid())).replace('__EVERY__', str(EVERY))
        self.sensors = Stream(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand',
                               base64.b64encode(script.encode('utf-16-le')).decode()]
                              if ctypes.windll.shell32.IsUserAnAdmin() else None)
        self.before = self.times()

    @staticmethod
    def times():
        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return idle.value, kernel.value + user.value  # kernel time includes idle

    @staticmethod
    def disks():
        """Every fixed drive with a letter. Cloud drives also say they are fixed, but have no real volume."""
        kernel, found = ctypes.windll.kernel32, []
        letters = kernel.GetLogicalDrives()
        for name in (chr(65 + i) + ':' for i in range(26) if letters >> i & 1):
            device = ctypes.create_unicode_buffer(500)
            kernel.QueryDosDeviceW(name, device, 500)
            if kernel.GetDriveTypeW(name + '\\') == 3 and device.value.startswith('\\Device\\HarddiskVolume'):
                try:
                    disk = shutil.disk_usage(name + '\\')
                except OSError:  # locked or just unplugged
                    continue
                found.append([name, disk.used, disk.total])
        return found

    def read(self):
        now = self.times()
        idle, total = now[0] - self.before[0], now[1] - self.before[1]
        self.before = now
        memory = (ctypes.c_ulonglong * 8)()
        ctypes.cast(memory, ctypes.POINTER(ctypes.c_ulong))[0] = ctypes.sizeof(memory)
        ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(memory)
        temps = self.sensors.latest()
        return {'cpu': round(100 * (1 - idle / total), 1) if total else None,
                'gpu': temps.get('gpu_uso'),
                'mem': [memory[1] - memory[2], memory[1]] if ok else None,
                'discos': self.disks(),
                'temp': {k: temps.get(k) for k in ('cpu', 'gpu')}}

    @staticmethod
    def addresses():
        try:
            return socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            return []


class Mac:
    def __init__(self):
        path = next((p for p in ('/opt/homebrew/bin/macmon', '/usr/local/bin/macmon') if os.access(p, os.X_OK)), None)
        self.macmon = Stream([path, 'pipe', '-i', str(EVERY * 1000)] if path else None)

    def read(self):
        line = self.macmon.latest()
        ratio, memory, temps = line.get('cpu_active_ratio'), line.get('memory') or {}, line.get('temp') or {}
        gpu = line.get('gpu_active_ratio')
        try:
            disk = shutil.disk_usage('/System/Volumes/Data')
        except OSError:
            disk = shutil.disk_usage('/')
        used, total = memory.get('ram_usage'), memory.get('ram_total')
        return {'cpu': round(100 * ratio, 1) if ratio is not None else None,
                'gpu': round(100 * gpu, 1) if gpu is not None else None,
                'mem': [used, total] if total and used is not None else None,
                'discos': [['', disk.total - disk.free, disk.total]],  # APFS volumes share the free space
                'temp': {k: round(v, 1) if v and v > 0 else None
                         for k, v in (('cpu', temps.get('cpu_temp_avg')), ('gpu', temps.get('gpu_temp_avg')))}}

    @staticmethod
    def addresses():
        return re.findall(r'inet (\d+\.\d+\.\d+\.\d+)', run('/sbin/ifconfig'))


class Linux:
    def __init__(self):
        self.before = self.times()

    @staticmethod
    def text(path):
        try:
            with open(path) as f:
                return f.read().strip()
        except OSError:
            return ''

    @classmethod
    def times(cls):
        ticks = [int(n) for n in cls.text('/proc/stat').split('\n')[0].split()[1:9]]
        return (ticks[3] + ticks[4], sum(ticks)) if len(ticks) == 8 else (0, 0)  # idle + iowait

    @classmethod
    def card(cls):
        """The graphics card that drives a screen: with two, the other one may just be idling."""
        for status in sorted(glob.glob('/sys/class/drm/card*-*/status')):
            if cls.text(status) == 'connected':
                return os.path.join(os.path.dirname(status), 'device', 'device')
        return None

    @classmethod
    def heat(cls, folders, labels):
        for folder in folders:
            for label in sorted(glob.glob(os.path.join(folder, 'temp*_label'))):
                if cls.text(label) in labels:
                    value = cls.text(label[:-len('label')] + 'input')
                    if value.isdigit() and int(value) > 0:
                        return round(int(value) / 1000, 1)
        return None

    def read(self):
        now = self.times()
        idle, total = now[0] - self.before[0], now[1] - self.before[1]
        self.before = now
        memory = dict(re.findall(r'(\w+):\s+(\d+) kB', self.text('/proc/meminfo')))
        size, free = int(memory.get('MemTotal', 0)) * 1024, memory.get('MemAvailable')
        disk, card = shutil.disk_usage(os.path.expanduser('~')), self.card()
        load = self.text(os.path.join(card, 'gpu_busy_percent')) if card else ''  # amdgpu only
        return {'cpu': round(100 * (1 - idle / total), 1) if total else None,
                'gpu': int(load) if load.isdigit() else None,
                'mem': [size - int(free) * 1024, size] if size and free else None,
                'discos': [['', disk.total - disk.free, disk.total]],
                'temp': {'cpu': self.heat(sorted(glob.glob('/sys/class/hwmon/hwmon*')), ('Package id 0', 'Tctl')),
                         'gpu': self.heat(glob.glob(os.path.join(card, 'hwmon', 'hwmon*')), ('edge',)) if card else None}}

    @staticmethod
    def addresses():
        return re.findall(r'inet (\d+\.\d+\.\d+\.\d+)', run('ip', '-4', '-o', 'addr'))


def environment():
    try:
        with open(os.path.join(T3, 'environment-id')) as f:
            return f.read().strip()
    except OSError:
        return None


def waiting(db):
    """Threads whose agent ended its turn but goes on when a background task does.

    Their run is already "completed": only the provider thread knows. A command
    nobody awaits, such as a dev server, is not work in progress. The CASE is the
    one T3 has an index for.
    """
    found = set()
    for thread, payload in db.execute(
            'SELECT thread_id, payload_json FROM orchestration_v2_projection_provider_threads'
            ' WHERE CASE WHEN json_valid(payload_json)'
            " THEN json_array_length(payload_json, '$.pendingBackgroundTasks') > 0 ELSE 0 END"):
        if any(task.get('awaited') or task.get('kind') == 'subagent'
               for task in json.loads(payload)['pendingBackgroundTasks']):
            found.add(thread)
    return found


def threads():
    """T3 threads at work: answering now, or waiting for a background task ("espera").

    delegatedFrom is what T3 records when another machine starts one.
    """
    path = os.path.join(T3, 'statev2.sqlite').replace('\\', '/')
    try:
        db = sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=2)
    except sqlite3.Error:
        return None
    try:
        paused = sorted(waiting(db))
        rows = db.execute(
            'SELECT t.title, MIN(r.requested_at), t.payload_json, p.title'
            ' FROM orchestration_v2_projection_threads t'
            ' LEFT JOIN orchestration_v2_projection_runs r ON r.thread_id = t.thread_id AND r.status NOT IN (%s)'
            ' LEFT JOIN projection_projects p ON p.project_id = t.project_id'
            ' WHERE t.deleted_at IS NULL AND (r.thread_id IS NOT NULL OR t.thread_id IN (%s))'
            ' GROUP BY t.thread_id ORDER BY MIN(r.requested_at) IS NULL, MIN(r.requested_at), t.title'
            % (','.join('?' * len(FINISHED)), ','.join('?' * len(paused))), (*FINISHED, *paused)).fetchall()
        return [{'titulo': title, 'proyecto': project, 'espera': since is None,
                 'origen': (json.loads(payload).get('delegatedFrom') or {}).get('environmentId')}
                for title, since, payload, project in rows]
    except (sqlite3.Error, ValueError, TypeError, AttributeError, KeyError):
        return None  # another T3 version, or busy: unknown is not "none"
    finally:
        db.close()


def connections():
    """TCP connections in netstat's order; Linux may only have ss, which puts the state first."""
    if not LINUX:
        return run('netstat', '-an', '-p', 'tcp')
    return re.sub(r'(?m)^ESTAB(.*)$', r'\1 ESTAB', run('ss', '-tan'))


def ssh_in():
    """Addresses with an SSH session open here, without the one that runs this reader."""
    mine = os.environ.get('SSH_CONNECTION', '').split()[:2]
    found = set()
    for line in connections().splitlines():
        match = re.search(r'(\d+\.\d+\.\d+\.\d+)[.:](\d+)\s+(\d+\.\d+\.\d+\.\d+)[.:](\d+)\s+ESTAB', line)
        if match and match.group(2) == '22' and [match.group(3), match.group(4)] != mine:
            found.add(match.group(3))
    return sorted(found)


def main():
    machine = Windows() if WINDOWS else Linux() if LINUX else Mac()
    time.sleep(1)
    ips, checked = [], 0
    while True:
        start = time.time()
        if start - checked > 60:
            ips, checked = machine.addresses(), start
        row = {'env': environment(), 'ips': ips, 'hilos': threads(), 'ssh': ssh_in()}
        row.update(machine.read())
        try:
            print(json.dumps(row), flush=True)
        except (OSError, ValueError):
            os._exit(0)
        time.sleep(max(1, EVERY - (time.time() - start)))


if __name__ == '__main__':
    main()
