#!/usr/bin/env python3
"""Runs the tests of Supabase's own JavaScript client against the real Supabase and against Vivier.

  official.py VIVIER WORK [database] [storage] [auth]

Linux or WSL2, as a normal user, with git, Node.js 20 or later and npm. Downloads about 1.5 GB to WORK, which later
runs use again. Port 54321 must be free, because the tests call it.

Many of these tests never call a server. They are found by running all of them against one that refuses every request,
and do not count. A test that fails on the real Supabase does not count either."""
import http.server, json, os, re, shutil, signal, socket, subprocess, sys, threading, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE, COMMIT, PNPM, CLI = 'https://github.com/supabase/supabase-js', '85e9a78', '11.1.2', '3.8.0'
PACKAGES = {'database': 'postgrest-js', 'storage': 'storage-js', 'auth': 'auth-js'}
PORT = 54321
ENV = {**os.environ, 'SUPABASE_TELEMETRY_DISABLED': '1', 'SUPABASE_EXPERIMENTAL_STACK_ENABLED': '1', 'CI': '1'}


def run(*command, cwd=None, check=True):
    done = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=ENV)
    if check and done.returncode:
        sys.exit(f"Failed: {' '.join(command)}\n" + done.stdout.decode(errors='replace')[-3000:])


def free(port):
    with socket.socket() as probe:
        try:
            probe.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


class Refuse(http.server.BaseHTTPRequestHandler):
    """Refuses everything with a status that no client tries again."""
    protocol_version = 'HTTP/1.1'

    def refuse(self):
        self.rfile.read(int(self.headers.get('content-length') or 0))
        self.send_response(418)
        self.send_header('content-length', '2')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(b'{}')

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = refuse

    def log_message(self, *_):
        pass


class Project:
    """The project that comes with the tests of one package."""

    def __init__(self, work, package):
        self.package = f'{work}/supabase-js/packages/core/{package}'
        self.folder, self.template, self.clones = (f'{work}/{package}{end}' for end in ('', '-template', '-clones'))
        self.supabase = next(f'{work}/cli/node_modules/@supabase/{d}/bin/supabase' for d in os.listdir(f'{work}/cli/node_modules/@supabase') if d.startswith('cli-linux'))

    def cli(self, *args, check=True):
        run(self.supabase, *args, cwd=self.folder, check=check)

    def start(self):
        if os.path.exists(self.folder):
            self.cli('stop', check=False)
            self.cli('stack', 'destroy', '--yes', check=False)
        shutil.rmtree(self.folder, ignore_errors=True)
        shutil.copytree(f'{self.package}/test/supabase', f'{self.folder}/supabase')
        self.cli('start', '--runtime', 'native', '--preparation', 'on-demand', '--output-format', 'json')

    def jest(self, name):
        """The state of every test, by name."""
        out = f'{self.folder}-{name}.json'
        run('node_modules/.bin/jest', '--ci', '--runInBand', '--forceExit', '--coverage=false', '--json', '--outputFile=' + out, cwd=self.package, check=False)
        return {f"{os.path.basename(f['name'])}: {t['fullName']}": t for f in json.load(open(out))['testResults'] for t in f['assertionResults']}

    def on_supabase(self):
        self.start()
        try:
            return self.jest('real')
        finally:
            self.cli('stop')

    def on_nothing(self):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', PORT), Refuse)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            return self.jest('nothing')
        finally:
            server.shutdown()
            server.server_close()

    def on_vivier(self, vivier):
        self.start()
        shutil.rmtree(self.template, ignore_errors=True)
        shutil.rmtree(self.clones, ignore_errors=True)
        os.mkdir(self.clones)
        run(sys.executable, f'{REPO}/tools/make_template.py', self.supabase, self.folder, self.template)
        # Linux lends ports of this range to outgoing connections, for a moment.
        for _ in range(60):
            if free(PORT - 1) and free(PORT):
                break
            time.sleep(.5)
        run(vivier, 'once', self.template, self.clones, str(PORT - 1))
        try:
            return self.jest('vivier')
        finally:
            clone = f'{self.clones}/{PORT - 1}'
            for file, how in (('api.pid', signal.SIGTERM), ('data/postmaster.pid', signal.SIGQUIT)):
                os.kill(int(open(f'{clone}/{file}').readline()), how)
            if os.path.exists(f'{self.template}/mail'):
                port = open(f'{self.template}/mail').readline().strip()
                run('pkill', '-u', str(os.getuid()), '-f', '--', f'--smtp 127.0.0.1:{port}', check=False)


def prepare(work):
    if not os.path.exists(f'{work}/supabase-js/node_modules'):
        shutil.rmtree(f'{work}/supabase-js', ignore_errors=True)
        print('Downloading the tests')
        run('git', 'clone', '--filter=blob:none', SOURCE, f'{work}/supabase-js')
        run('git', 'checkout', COMMIT, cwd=f'{work}/supabase-js')
        run('npx', '--yes', f'pnpm@{PNPM}', 'install', '--frozen-lockfile', '--ignore-scripts', cwd=f'{work}/supabase-js')
        # The auth tests sign their keys with RSA, which Vivier does not know. Sign them, on both sides, with the secret
        # that every local project has.
        auth = f'{work}/supabase-js/packages/core/auth-js/test'
        for file, old, new in (('supabase/config.toml', r'signing_keys_path = .*\n', ''), ('lib/clients.ts', r"(?s)const signingKeysPath.*?export\(\{.*?\}\)\n", ''),
                               ('lib/clients.ts', r"privateKey,\s*\{ algorithm: 'RS256', keyid: rsaKey.kid \}", 'GOTRUE_JWT_SECRET')):
            text = open(f'{auth}/{file}').read()
            assert re.search(old, text), file
            open(f'{auth}/{file}', 'w').write(re.sub(old, new, text))
    if not os.path.exists(f'{work}/cli/node_modules'):
        os.makedirs(f'{work}/cli', exist_ok=True)
        run('npm', 'install', '--no-fund', '--no-audit', '--prefix', f'{work}/cli', f'supabase@{CLI}')


def main(vivier, work, names):
    prepare(work)
    for name in names:
        project = Project(work, PACKAGES[name])
        passes = lambda tests: {t for t, r in tests.items() if r['status'] == 'passed'}
        counted = passes(project.on_supabase()) - passes(project.on_nothing())
        ours = project.on_vivier(vivier)
        failed = sorted(counted - passes(ours))
        print(f'{name}: {len(counted) - len(failed)} of {len(counted)} ({100 * (len(counted) - len(failed)) / len(counted):.0f} %)')
        with open(f'{work}/{name}-failures.txt', 'w') as out:
            for t in failed:
                message = '\n'.join(ours[t]['failureMessages']) if t in ours else 'did not run'
                out.write(f'## {t}\n' + re.sub(r'\x1b\[[0-9;]*m', '', message)[:2000] + '\n\n')
        if failed:
            print(f'  the others are in {work}/{name}-failures.txt')


if __name__ == '__main__':
    if len(sys.argv) < 3 or not set(sys.argv[3:]) <= set(PACKAGES):
        sys.exit(__doc__)
    if os.geteuid() == 0:
        sys.exit('Postgres refuses root: run this as a normal user.')
    os.makedirs(sys.argv[2], exist_ok=True)
    main(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3:] or list(PACKAGES))
