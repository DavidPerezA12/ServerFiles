#!/usr/bin/env python3
"""One private, read-only page with every machine: CPU, GPU, memory, disk, temperature
and which machine is working on which.

While someone has the page open it keeps one SSH session per machine running
lector.py (sent through stdin, so nothing is installed there). Two minutes after
the last visit it closes them all. It listens on 127.0.0.1 only.
Machines are listed in maquinas.json, which stays out of git.
"""
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get('MAQUINAS_PORT', '20010'))
PYTHON = {'mac': 'PATH=/opt/homebrew/bin:/usr/local/bin:$PATH python3 -', 'windows': 'python -'}
STALE = 25   # seconds without a reading before a machine counts as disconnected
RETRY = 30   # seconds between connection attempts
QUIET = 60   # seconds without a line before a hung session is restarted
IDLE = 120   # seconds without a visit before every session is closed
STARTING = 20  # seconds a machine may take to answer after the page is opened
HIDDEN = {'creationflags': 0x08000000} if os.name == 'nt' else {}
LATEST, LOCK = {}, threading.Lock()


class Audience:
    """Whether anyone is looking. Sessions wait for it and are closed when it ends."""

    def __init__(self):
        self.watching, self.lock = threading.Event(), threading.Lock()
        self.seen = self.since = 0
        self.children = set()

    def visit(self):
        with self.lock:
            self.seen = time.time()
            if not self.watching.is_set():
                self.since = self.seen
                self.watching.set()

    def join(self, child):
        with self.lock:
            self.children.add(child)
            if not self.watching.is_set():
                child.kill()

    def leave(self, child):
        with self.lock:
            self.children.discard(child)

    def close_if_idle(self):
        with self.lock:
            if self.watching.is_set() and time.time() - self.seen > IDLE:
                self.watching.clear()
                for child in self.children:
                    child.kill()


AUDIENCE = Audience()


def command(machine):
    if not machine.get('ssh'):
        return [sys.executable, str(ROOT / 'lector.py')]
    return ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', '-o', 'ServerAliveInterval=5',
            '-o', 'ServerAliveCountMax=3', '-o', 'ControlMaster=no', '-o', 'ControlPath=none',
            '-o', 'ClearAllForwardings=yes', machine['ssh'], PYTHON[machine['sistema']]]


def watch(child):
    timer = threading.Timer(QUIET, child.kill)
    timer.daemon = True
    timer.start()
    return timer


def follow(machine):
    source, told = (ROOT / 'lector.py').read_bytes(), None
    while True:
        AUDIENCE.watching.wait()
        errors = tempfile.TemporaryFile()
        try:
            child = subprocess.Popen(command(machine), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=errors, **HIDDEN)
            quiet = watch(child)
            AUDIENCE.join(child)
            try:
                if machine.get('ssh'):
                    child.stdin.write(source)
                child.stdin.close()
                for line in child.stdout:
                    quiet.cancel()
                    quiet = watch(child)
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    with LOCK:
                        LATEST[machine['id']] = (time.time(), row)
            finally:
                quiet.cancel()
                AUDIENCE.leave(child)
                child.kill()
                child.wait()
                child.stdout.close()
            errors.seek(0)
            said = errors.read()[-2000:].decode('utf-8', 'replace').strip().splitlines()
            problem = said[-1] if said else 'closed without an error'
        except OSError as error:
            problem = str(error)
        finally:
            errors.close()
        if not AUDIENCE.watching.is_set():  # closed on purpose, not a failure
            continue
        if problem != told:  # a laptop asleep for days must not fill the log
            print(time.strftime('%Y-%m-%d %H:%M:%S'), machine['id'], problem, file=sys.stderr, flush=True)
            told = problem
        time.sleep(RETRY)


def state(machines, latest, now, since=0):
    """Join the readings: turn T3 environments and SSH addresses into machine ids."""
    rows = {m['id']: latest[m['id']][1] for m in machines if m['id'] in latest}
    alive = {i for i in rows if now - latest[i][0] < STALE}
    by_env = {row['env']: i for i, row in rows.items() if row.get('env')}
    by_ip = {}
    for i, row in rows.items():
        for ip in row.get('ips') or []:
            if not ip.startswith('127.'):
                by_ip.setdefault(ip, set()).add(i)
    result = []
    for m in machines:
        i, item = m['id'], {'id': m['id'], 'nombre': m['nombre'], 'aviso': m.get('aviso', 85),
                            'critico': m.get('critico', 95), 'viva': m['id'] in alive}
        if i not in alive:
            item['conectando'] = now - since < STARTING
        if i in rows:
            item['hace'] = round(now - latest[i][0])
        if i in alive:
            row = rows[i]
            item.update({k: row.get(k) for k in ('cpu', 'gpu', 'mem', 'discos', 'temp')})
            item['hilos'] = None if row.get('hilos') is None else [
                {'titulo': h['titulo'], 'proyecto': h.get('proyecto'), 'espera': bool(h.get('espera')),
                 'de': by_env.get(h['origen'], 'otra') if h['origen'] and h['origen'] != row.get('env') else i}
                for h in row['hilos']]
            # An address two machines share (two home networks) identifies neither.
            item['ssh'] = sorted({next(iter(by_ip[ip])) for ip in row.get('ssh') or []
                                  if len(by_ip.get(ip, ())) == 1} - {i})
        result.append(item)
    return {'at': now, 'maquinas': result}


def janitor():
    while True:
        time.sleep(5)
        AUDIENCE.close_if_idle()


class Handler(BaseHTTPRequestHandler):
    machines = []
    timeout = 15

    def do_GET(self):
        path = self.path.split('?')[0]
        if path.endswith('/api/estado'):
            AUDIENCE.visit()
            with LOCK:
                latest = dict(LATEST)
            data, kind = json.dumps(state(self.machines, latest, time.time(), AUDIENCE.since)).encode(), 'application/json'
        elif path.rstrip('/') in ('', '/maquinas'):
            data, kind = (ROOT / 'index.html').read_bytes(), 'text/html; charset=utf-8'
        else:
            self.send_error(404)
            return
        self.send_response(200)
        for name, value in (('Content-Type', kind), ('Content-Length', str(len(data))), ('Cache-Control', 'no-store'),
                            ('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy', 'no-referrer'),
                            ('Content-Security-Policy', "default-src 'self'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")):
            self.send_header(name, value)
        try:
            self.end_headers()
            self.wfile.write(data)
        except ConnectionError:
            pass

    def log_message(self, *args):
        pass


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):  # HTTPServer would look up a DNS name for 127.0.0.1
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def main():
    Handler.machines = json.loads((ROOT / 'maquinas.json').read_text(encoding='utf-8'))['maquinas']
    for machine in Handler.machines:
        if machine.get('ssh') and machine.get('sistema') not in PYTHON:
            sys.exit(f"maquinas.json: '{machine['id']}' needs \"sistema\": " + ' or '.join(PYTHON))
    for machine in Handler.machines:
        threading.Thread(target=follow, args=(machine,), daemon=True).start()
    threading.Thread(target=janitor, daemon=True).start()
    print(f'http://127.0.0.1:{PORT}/', flush=True)
    LocalServer(('127.0.0.1', PORT), Handler).serve_forever()


if __name__ == '__main__':
    main()
