#!/usr/bin/env python3
"""Measures the real local Supabase and Vivier on the demo project, and prints a table.

  bench.py SUPABASE_BIN PROJECT VIVIER TEMPLATE ROOT

PROJECT is a stopped copy of demo/, which this destroys and starts again; ROOT is an empty directory. As a normal
user, or as root when there is a `postgres` user."""
import json, os, re, signal, statistics, subprocess, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../tests'))
from api import PASSWORD, PUBLISHABLE, SECRET, Api

supabase, project, vivier, template, root = sys.argv[1:6]
AS_POSTGRES = {'user': 'postgres', 'group': 'postgres'} if os.geteuid() == 0 else {}
ENV = dict(os.environ, SUPABASE_TELEMETRY_DISABLED='1', SUPABASE_EXPERIMENTAL_STACK_ENABLED='1', **({'SUPABASE_NATIVE_POSTGRES_USER': 'postgres'} if AS_POSTGRES else {}))
SIGN_IN = '/auth/v1/token?grant_type=password'
# What belongs to each side, by command line. Both have a Postgres, which counts too.
PROCESSES = {'postgres': r'postgres-portable-real|^postgres:', 'real': r'bin/postgrest|auth-wrapped|/storage/|__supabase_stack', 'vivier': r'vivier api '}


def run(*command, cwd='/', **options):
    done = subprocess.run(list(map(str, command)), cwd=cwd, env=ENV, stdin=subprocess.DEVNULL, capture_output=True, text=True, **options)
    if done.returncode:
        sys.exit(f'{command}: {done.stderr[-800:]}')
    return done.stdout


def memory():
    """MiB used by the API and by Postgres, with shared pages split between those that share them."""
    total = 0
    for pid in filter(str.isdigit, os.listdir('/proc')):
        try:
            command = open(f'/proc/{pid}/cmdline').read().replace('\0', ' ')
            if any(re.search(p, command) for p in PROCESSES.values()):
                total += int(re.search(r'Pss:\s+(\d+)', open(f'/proc/{pid}/smaps_rollup').read())[1]) / 1024
        except (OSError, TypeError):
            continue
    return total


def timed(act):
    start = time.perf_counter()
    result = act()
    return (time.perf_counter() - start) * 1000, result


def first_use(api):
    """What an agent does first: create an account, sign in, and read."""
    api.login(api.user()[0])
    status, rows, _ = api.send('GET', '/rest/v1/todos?done=is.true&limit=20')
    assert status == 200 and len(rows) == 20


def load(api):
    email = api.user()[0]
    token = api.login(email)['access_token']
    api.send('POST', '/rest/v1/todos', [{'title': f'mine {i}'} for i in range(20)], token)
    cases = {
        'Rows under row-level security': ('GET', '/rest/v1/todos?select=id,title,done&order=id', None, token),
        'Embedded table': ('GET', '/rest/v1/lists?select=name,todos(id,title)&id=eq.1', None, SECRET),
        'Function call': ('POST', '/rest/v1/rpc/search?limit=10', {'word': 'mine'}, token),
        'Current user': ('GET', '/auth/v1/user', None, token),
        'Password sign-in': ('POST', SIGN_IN, {'email': email, 'password': PASSWORD}, PUBLISHABLE),
    }
    results = {}
    for name, (method, path, body, bearer) in cases.items():
        headers = json.dumps({'apikey': SECRET if bearer == SECRET else PUBLISHABLE, 'authorization': f'Bearer {bearer}', 'content-type': 'application/json'})
        ask = lambda connections, seconds: json.loads(run('node', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'load.mjs'), api.url + path, method, headers, json.dumps(body) if body else '', connections, seconds))
        ask(4, 1.5)
        results[name] = ask(1, 3)[1], ask(16, 5)[0]
    return results


def supabase_side():
    starts, uses = [], []
    for _ in range(3):
        subprocess.run([supabase, 'stack', 'destroy', '--yes'], cwd=project, env=ENV, stdin=subprocess.DEVNULL, capture_output=True)
        spent, out = timed(lambda: run(supabase, 'start', '--runtime', 'native', '--preparation', 'on-demand', '--output-format', 'json', cwd=project))
        api = Api(re.search(r'"API_URL":\s*"([^"]+)', out)[1], '')
        starts.append(spent)
        uses.append(timed(lambda: first_use(api))[0])
    used = memory()
    results = load(api)
    run(supabase, 'stop', cwd=project)
    return statistics.median(starts), statistics.median(uses), used, results


def vivier_side():
    socket = root + '/bench.sock'
    server = subprocess.Popen([vivier, 'serve', template, root, socket, '--port', '16000', '--count', '3'], stdout=subprocess.PIPE, text=True, cwd='/', **AS_POSTGRES)
    try:
        server.stdout.readline()
        gets, uses, ports = [], [], []
        for _ in range(10):
            time.sleep(.6)          # the reserve refills
            spent, card = timed(lambda: run(vivier, 'get', socket, **AS_POSTGRES))
            ports.append(re.search(r':(\d+)/postgres', card)[1])
            api = Api(re.search('API_URL=(.*)', card)[1], '')
            gets.append(spent)
            uses.append(timed(lambda: first_use(api))[0])
        server.kill()
        fresh = [timed(lambda: run(vivier, 'once', template, root, port, **AS_POSTGRES))[0] for port in range(17000, 17010, 2)]
        projects = [name for name in os.listdir(root) if name.isdigit()]
        used = memory() / len(projects)
        return statistics.median(gets), statistics.median(fresh), statistics.median(uses), used, load(api)
    finally:
        server.kill()
        for name in filter(str.isdigit, os.listdir(root)):
            for pid_file, sig in (('api.pid', signal.SIGTERM), ('data/postmaster.pid', signal.SIGQUIT)):
                try:
                    os.kill(int(open(f'{root}/{name}/{pid_file}').readline()), sig)
                except (OSError, ValueError):
                    pass


start, use, mib, real = supabase_side()
get, fresh, our_use, our_mib, ours = vivier_side()
print('| | Supabase | Vivier | |\n|---|---:|---:|---:|')
row = lambda name, a, b, gain, unit='', digits=0: print(f'| {name} | {a:,.{digits}f}{unit} | {b:,.{digits}f}{unit} | {gain:.{0 if gain >= 10 else 1}f}x |')
row('New project, from the reserve', start, get, start / get, ' ms', 1)
row('New project, cloned on demand', start, fresh, start / fresh, ' ms')
row('New project, first account, sign-in and read', start + use, get + our_use, (start + use) / (get + our_use), ' ms')
row('Memory per project', mib, our_mib, mib / our_mib, ' MiB')
for name in real:
    row(f'{name}, one at a time', real[name][0], ours[name][0], real[name][0] / ours[name][0], ' ms', 2)
for name in real:
    row(f'{name}, 16 connections', real[name][1], ours[name][1], ours[name][1] / real[name][1], '/s')
