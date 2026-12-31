#!/usr/bin/env python3
"""Checks the reserve: projects are separate, `rm` removes one, and `serve` can be killed and started again.

  reserve.py VIVIER TEMPLATE ROOT    as a normal user; ROOT is an empty directory"""
import os, signal, socket as sockets, subprocess, sys
from api import SECRET, Api

vivier, template, root = sys.argv[1:4]
socket = root + '/vivier.sock'


def run(*args):
    return subprocess.run([vivier, *map(str, args)], capture_output=True, text=True)


def serve(count):
    server = subprocess.Popen([vivier, 'serve', template, root, socket, '--port', '15000', '--count', str(count)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    line = server.stdout.readline()
    assert line == f'ready {count}\n', line + server.stderr.read()
    return server


def get():
    card = dict(line.split('=', 1) for line in run('get', socket).stdout.splitlines())
    return int(card['DB_URL'].rsplit(':', 1)[1].split('/')[0]), Api(card['API_URL'], '')


def rows(api):
    return len(api.send('GET', '/rest/v1/lists', key=SECRET)[1])


# A port lent to another program: nothing listens on it, so only Postgres can find out that it is taken.
lent = sockets.socket()
lent.bind(('127.0.0.1', 15000))
server = serve(2)
try:
    (first, a), (second, b) = get(), get()
    assert first != second and 15000 not in (first, second)
    print('ok     a port that is taken is skipped')
    a.send('POST', '/rest/v1/lists', {'name': 'only here'}, key=SECRET)
    assert (rows(a), rows(b)) == (11, 10), 'projects share data'
    third, c = get()                                 # the reserve refilled itself, or this waits for a new one
    assert rows(c) == 10
    print('ok     projects are separate')

    assert run('rm', socket, second).stdout == 'ok\n'
    assert not os.path.exists(f'{root}/{second}') and b.send('GET', '/rest/v1/lists')[0] == 0
    assert run('rm', socket, second).stdout == 'error\n' and run('rm', socket, 1).stdout == 'error\n'
    print('ok     a removed project is gone')

    assert run('serve', template, root, socket).returncode == 1
    print('ok     a second serve is refused')

    server.kill()
    server.wait()
    server = serve(1)
    fourth, d = get()
    assert fourth not in (first, third) and (rows(a), rows(c), rows(d)) == (11, 10, 10)
    assert not os.path.exists(f'{root}/{first}/{os.path.basename(template)}'), 'a project was written over'
    assert run('rm', socket, first).stdout == 'ok\n', 'projects of the earlier serve can be removed'
    print('ok     serve starts again beside the projects it left')
finally:
    server.kill()
    server.wait()
    for name in filter(str.isdigit, os.listdir(root)):
        for pid_file, sig in (('api.pid', signal.SIGTERM), ('data/postmaster.pid', signal.SIGQUIT)):
            try:
                os.kill(int(open(f'{root}/{name}/{pid_file}').readline()), sig)
            except (OSError, ValueError):
                pass
