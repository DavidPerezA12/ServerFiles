"""Check how the all-machines page joins readings. Uses made-up machines only."""
from pathlib import Path
import http.client
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

FOLDER = Path(__file__).resolve().parents[1] / 'monitoring/maquinas'
sys.path.insert(0, str(FOLDER))
import lector  # noqa: E402
import server  # noqa: E402

MACHINES = [{'id': 'a', 'nombre': 'A'}, {'id': 'b', 'nombre': 'B'}, {'id': 'c', 'nombre': 'C'}]


def reading(env, ips, threads=(), ssh=()):
    return {'env': env, 'ips': ips, 'ssh': list(ssh), 'cpu': 1, 'mem': [1, 2], 'discos': [['', 1, 2]], 'temp': {},
            'hilos': None if threads is None else [{'titulo': 't', 'origen': o, 'proyecto': 'P'} for o in threads]}


class StateTests(unittest.TestCase):
    def join(self, **rows):
        result = server.state(MACHINES, {k: v for k, v in rows.items()}, 100)
        return {m['id']: m for m in result['maquinas']}

    def test_delegated_threads_name_their_origin(self):
        m = self.join(a=(99, reading('ea', [])), b=(99, reading('eb', [], [None, 'ea', 'unknown', 'eb'])))
        self.assertEqual([h['de'] for h in m['b']['hilos']], ['b', 'a', 'otra', 'b'])
        self.assertEqual(m['b']['hilos'][0]['proyecto'], 'P')

    def test_origin_is_known_even_if_it_just_disconnected(self):
        m = self.join(a=(10, reading('ea', [])), b=(99, reading('eb', [], ['ea'])))
        self.assertFalse(m['a']['viva'])
        self.assertNotIn('cpu', m['a'])
        self.assertEqual(m['b']['hilos'][0]['de'], 'a')

    def test_never_seen_machine_is_disconnected(self):
        self.assertFalse(self.join()['c']['viva'])

    def test_waiting_threads_are_told_apart(self):
        row = reading('ea', [], [None, None])
        row['hilos'][1]['espera'] = True
        self.assertEqual([h['espera'] for h in self.join(a=(99, row))['a']['hilos']], [False, True])

    def test_gpu_load_reaches_the_page_and_missing_is_not_zero(self):
        m = self.join(a=(99, {**reading('ea', []), 'gpu': 0}), b=(99, reading('eb', [])))
        self.assertEqual(m['a']['gpu'], 0)
        self.assertIsNone(m['b']['gpu'])

    def test_unreadable_threads_are_not_zero(self):
        self.assertIsNone(self.join(a=(99, reading('ea', [], None)))['a']['hilos'])

    def test_ssh_ignores_unknown_and_shared_addresses(self):
        m = self.join(a=(99, reading('ea', ['10.0.0.1', '127.0.0.1'])), b=(99, reading('eb', ['10.0.0.2', '10.0.0.9'])),
                      c=(99, reading('ec', ['10.0.0.9'], (), ['10.0.0.1', '10.0.0.9', '10.0.0.77', '127.0.0.1'])))
        self.assertEqual(m['c']['ssh'], ['a'])

    def test_reader_is_ascii(self):
        (FOLDER / 'lector.py').read_bytes().decode('ascii')


    def test_connecting_is_not_the_same_as_disconnected(self):
        remote = [{'id': 'a', 'nombre': 'A', 'ssh': 'user@host', 'sistema': 'mac'}]
        for since, expected, estado in ((95, True, 'conectando'), (10, False, 'desconectada')):
            machine = server.state(remote, {}, 100, since)['maquinas'][0]
            self.assertFalse(machine['viva'])
            self.assertEqual(machine['conectando'], expected)
            self.assertEqual(machine['estado'], estado)

    def test_offline_peer_is_immediately_disconnected_not_connecting(self):
        remote = [{'id': 'a', 'nombre': 'A', 'ssh': 'user@box', 'sistema': 'windows'}]
        machine = server.state(remote, {}, 100, since=98, session=1, peers={'box': False})['maquinas'][0]
        self.assertEqual(machine['estado'], 'desconectada')
        self.assertFalse(machine['conectando'])

    def test_failed_attempt_stops_connecting_and_separates_offline_from_unresponsive(self):
        remote = [{'id': 'a', 'nombre': 'A', 'ssh': 'user@box', 'sistema': 'windows'}]
        offline = server.state(remote, {}, 100, since=95, session=2,
                               attempts={'a': {'session': 2, 'estado': 'desconectada'}})['maquinas'][0]
        self.assertEqual(offline['estado'], 'desconectada')
        self.assertFalse(offline['conectando'])
        unresponsive = server.state(remote, {}, 100, since=95, session=2,
                                    attempts={'a': {'session': 2, 'estado': 'sin_respuesta'}})['maquinas'][0]
        self.assertEqual(unresponsive['estado'], 'sin_respuesta')
        self.assertFalse(unresponsive['conectando'])
        # A failure from an older viewing session does not block reconnecting in a new session.
        reconnecting = server.state(remote, {}, 100, since=95, session=3,
                                    attempts={'a': {'session': 2, 'estado': 'desconectada'}})['maquinas'][0]
        self.assertEqual(reconnecting['estado'], 'conectando')

    def test_classify_failure_separates_offline_from_ssh_or_local_errors(self):
        remote = {'id': 'a', 'nombre': 'A', 'ssh': 'user@box', 'sistema': 'mac'}
        local = {'id': 'm', 'nombre': 'M', 'ssh': None}
        self.assertEqual(server.classify_failure(local, 'closed without an error'), 'sin_respuesta')
        self.assertEqual(server.classify_failure(remote, 'ssh: connect to host box port 22: Operation timed out'),
                         'desconectada')
        self.assertEqual(server.classify_failure(remote, 'ssh: connect to host box port 22: Connection refused'),
                         'sin_respuesta')
        self.assertEqual(server.classify_failure(remote, 'Permission denied (publickey).'), 'sin_respuesta')
        self.assertEqual(server.classify_failure(remote, 'Operation timed out', online=True), 'sin_respuesta')
        self.assertEqual(server.classify_failure(remote, 'Connection refused', online=False), 'desconectada')


class AudienceTests(unittest.TestCase):
    def until(self, condition):
        end = time.time() + 15
        while time.time() < end:
            if condition():
                return True
            time.sleep(0.05)
        return False

    def test_reads_only_while_someone_is_looking(self):
        code = "import time\nwhile True: print('{}', flush=True); time.sleep(.1)"
        before = server.command, server.IDLE, server.AUDIENCE
        audience = server.AUDIENCE = server.Audience()
        server.command, server.IDLE = lambda machine: [sys.executable, '-c', code], 0.3
        server.LATEST.pop('x', None)
        try:
            threading.Thread(target=server.follow, args=({'id': 'x'},), daemon=True).start()
            time.sleep(0.5)
            self.assertFalse(audience.children)  # nobody has opened the page
            for _ in range(2):  # and it comes back on the next visit
                server.LATEST.pop('x', None)
                audience.visit()
                self.assertTrue(self.until(lambda: 'x' in server.LATEST))
                child = next(iter(audience.children))
                time.sleep(0.4)
                audience.close_if_idle()
                self.assertTrue(self.until(lambda: not audience.children and child.poll() is not None))
        finally:
            audience.watching.clear()
            server.command, server.IDLE = before[:2]


class ReaderTests(unittest.TestCase):
    def threads(self, payload, status='running', table='orchestration_v2_projection_threads', tasks=()):
        with tempfile.TemporaryDirectory() as folder:
            db = sqlite3.connect(os.path.join(folder, 'statev2.sqlite'))
            db.execute(f'CREATE TABLE {table} (thread_id, project_id, title, deleted_at, payload_json)')
            db.execute('CREATE TABLE orchestration_v2_projection_runs (thread_id, status, requested_at)')
            db.execute('CREATE TABLE orchestration_v2_projection_provider_threads (thread_id, payload_json)')
            db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('t', ?)",
                       (json.dumps({'pendingBackgroundTasks': list(tasks)}),))
            db.execute('CREATE TABLE projection_projects (project_id, title)')
            db.execute(f"INSERT INTO {table} VALUES ('t', 'p', 'Title', NULL, ?)", (payload,))
            db.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('t', ?, '1')", (status,))
            db.execute("INSERT INTO projection_projects VALUES ('p', 'Project')")
            db.commit()
            db.close()
            before, lector.T3 = lector.T3, folder
            try:
                return lector.threads()
            finally:
                lector.T3 = before

    def test_active_thread_with_its_origin(self):
        self.assertEqual(self.threads(json.dumps({'delegatedFrom': {'environmentId': 'ea'}})),
                         [{'titulo': 'Title', 'proyecto': 'Project', 'espera': False, 'origen': 'ea'}])
        self.assertIsNone(self.threads('{}')[0]['origen'])

    def test_finished_thread_is_left_out(self):
        self.assertEqual(self.threads('{}', status='completed'), [])

    def test_thread_waiting_for_a_task_is_still_at_work(self):
        for task in ({'kind': 'command', 'awaited': True}, {'kind': 'subagent'}):
            self.assertEqual([h['espera'] for h in self.threads('{}', 'completed', tasks=[task])], [True], task)
            self.assertEqual([h['espera'] for h in self.threads('{}', 'running', tasks=[task])], [False], task)

    def test_a_command_nobody_awaits_is_not_work(self):
        self.assertEqual(self.threads('{}', 'completed', tasks=[{'kind': 'command'}]), [])

    def test_another_t3_format_is_unknown_and_never_raises(self):
        for payload in (None, '', '[]', '{"delegatedFrom": "ea"}'):
            self.assertIsNone(self.threads(payload), payload)
        self.assertIsNone(self.threads('{}', table='renamed'))

    def test_mac_gpu_load(self):
        machine = object.__new__(lector.Mac)
        for line, expected in (({'gpu_active_ratio': 0.485}, 48.5), ({'gpu_active_ratio': 0.0}, 0), ({}, None)):
            machine.macmon = type('Fake', (), {'latest': lambda self, line=line: line})()
            self.assertEqual(machine.read()['gpu'], expected)

    def test_intel_mac_sensors(self):
        self.assertEqual(lector.ctypes.sizeof(lector.SMCValue), 80)  # what the driver expects
        self.assertEqual(lector.SMC.degrees(b'sp78', b'\x3a\x80'), 58.5)
        self.assertEqual(lector.SMC.degrees(b'flt ', b'\x00\x00\x6a\x42'), 58.5)
        self.assertIsNone(lector.SMC.degrees(b'sp78', b'\x00\x00'))  # a sensor that is off reads 0
        self.assertIsNone(lector.SMC.degrees(b'ui8 ', b'\x3a'))

    def test_intel_mac_memory(self):
        listing = ('Mach Virtual Memory Statistics: (page size of 4096 bytes)\n' + ''.join(
            f'{name}: {n:>12}.\n' for name, n in (
                ('Pages active', 100), ('Pages inactive', 80), ('Pages speculative', 5), ('Pages wired down', 50),
                ('Pages purgeable', 10), ('File-backed pages', 60), ('Pages occupied by compressor', 20))))
        before = lector.run
        try:
            lector.run = lambda *cmd: '17179869184\n' if 'hw.memsize' in cmd else listing
            self.assertEqual(lector.IntelMac.memory(), [185 * 4096, 17179869184])
            lector.run = lambda *cmd: ''
            self.assertIsNone(lector.IntelMac.memory())
        finally:
            lector.run = before

    def test_linux_heat_and_missing_values(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (('temp1_label', 'Package id 0'), ('temp1_input', '57000'), ('temp2_label', 'edge'),
                               ('temp2_input', '0')):
                Path(folder, name).write_text(text + '\n')
            self.assertEqual(lector.Linux.heat([folder], ('Package id 0', 'Tctl')), 57.0)
            self.assertIsNone(lector.Linux.heat([folder], ('edge',)))  # a card that is off reads 0
            self.assertIsNone(lector.Linux.heat([], ('edge',)))

    def test_linux_ssh_sessions_leave_out_ours_and_outgoing(self):
        listing = ('State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n'
                   'LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\n'
                   'ESTAB  0 0 10.0.0.5:22 10.0.0.1:50000\n'
                   'ESTAB  0 0 10.0.0.5:22 10.0.0.2:50001\n'
                   'ESTAB  0 0 10.0.0.5:40000 10.0.0.3:22\n')
        before = lector.LINUX, lector.run, os.environ.get('SSH_CONNECTION')
        lector.LINUX, lector.run = True, lambda *cmd: listing if cmd[0] == 'ss' else ''
        os.environ['SSH_CONNECTION'] = '10.0.0.1 50000 10.0.0.5 22'
        try:
            self.assertEqual(lector.ssh_in(), ['10.0.0.2'])
        finally:
            lector.LINUX, lector.run = before[:2]
            if before[2] is None:
                del os.environ['SSH_CONNECTION']
            else:
                os.environ['SSH_CONNECTION'] = before[2]

    def test_quiet_helper_gives_no_reading(self):
        stream = lector.Stream(None)
        self.assertEqual(stream.latest(), {})


class HttpTests(unittest.TestCase):
    def test_paths(self):
        web = server.LocalServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        try:
            for path, status in (('/', 200), ('/maquinas', 200), ('/maquinas/', 200), ('/api/estado', 200),
                                 ('/maquinas/api/estado', 200), ('/maquinas.json', 404), ('/other/', 404)):
                connection = http.client.HTTPConnection('127.0.0.1', web.server_port, timeout=5)
                connection.request('GET', path)
                self.assertEqual(connection.getresponse().status, status, path)
                connection.close()
        finally:
            web.shutdown()
            web.server_close()


if __name__ == '__main__':
    unittest.main()
