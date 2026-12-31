#!/usr/bin/env python3
"""Turns a local Supabase project into a Vivier template.

  make_template.py SUPABASE_BIN PROJECT_DIR OUT

Start the project first, with its migrations and seeds:
  SUPABASE_EXPERIMENTAL_STACK_ENABLED=1 supabase start --runtime native
This stops it, so that its data directory is complete and clones need no recovery. Linux only."""
import json, os, re, shutil, subprocess, sys, urllib.error, urllib.request

# Supabase's own subjects and links, for the mails that a project does not customize.
MAILS = {
    'confirmation': ('Confirm your email', 'Confirm'), 'recovery': ('Reset your password', 'Reset password'), 'magic_link': ('Your sign-in link', 'Sign in'),
    'invite': ('You have been invited', 'Accept'), 'email_change': ('Confirm your new email', 'Confirm'), 'reauthentication': ('Your code', 'Code'),
}


def fetch(url):
    return urllib.request.urlopen(url, timeout=60).read().decode()


def wake(url):
    """A service starts on its first request, even one that it refuses."""
    try:
        fetch(url)
    except urllib.error.HTTPError:
        pass


def processes():
    """The number, arguments and environment of every process that can be read."""
    for pid in filter(str.isdigit, os.listdir('/proc')):
        try:
            yield pid, *(open(f'/proc/{pid}/{name}', 'rb').read().decode().split('\0')[:-1] for name in ('cmdline', 'environ'))
        except (OSError, UnicodeDecodeError):
            continue


def find_postgres(stack):
    for _, args, env in processes():
        if '-D' in args and '-p' in args and f'/{stack}/' in args[args.index('-D') + 1]:
            return args, env
    sys.exit('Could not find the Postgres server of this project. Was it started with --runtime native?')


def milliseconds(duration):
    """Go's notation, such as 1m30s."""
    units = {'ms': 1, 's': 1000, 'm': 60_000, 'h': 3_600_000}
    return int(sum(float(n) * units[u] for n, u in re.findall(r'([\d.]+)(ms|s|m|h)', duration)))


def service(variable, text):
    """What a service of this project was given: the environment where `variable` contains `text`."""
    for _, _, env in processes():
        found = dict(e.split('=', 1) for e in env if '=' in e)
        if text in found.get(variable, ''):
            return found
    sys.exit(f'Could not find the service of this project that has {variable}.')


def rest_settings(db_port):
    rest = service('PGRST_DB_URI', f':{db_port}/')
    return {
        'schemas': [s.strip() for s in rest['PGRST_DB_SCHEMAS'].split(',')], 'max_rows': int(rest.get('PGRST_DB_MAX_ROWS') or 1000),
        'search_path': rest.get('PGRST_DB_EXTRA_SEARCH_PATH') or 'public',
    }


def auth_settings(api):
    auth = service('API_EXTERNAL_URL', api)
    get = lambda name, default='': auth.get('GOTRUE_' + name) or default

    def mail(name):
        subject, word = MAILS[name]
        url = get('MAILER_TEMPLATES_' + name.upper())
        html = fetch(url) if url else f'<h2>{subject}</h2><p><a href="{{{{ .ConfirmationURL }}}}">{word}</a></p><p>{{{{ .Token }}}}</p>'
        return {'subject': get('MAILER_SUBJECTS_' + name.upper(), subject), 'html': html}

    on = lambda pattern: any(re.fullmatch('GOTRUE_' + pattern, name) and value == 'true' for name, value in auth.items())
    others = {'linking': 'SECURITY_MANUAL_LINKING_ENABLED', 'providers': r'EXTERNAL_(?!EMAIL|PHONE|ANONYMOUS|WEB3)\w+_ENABLED', 'sso': 'SAML_ENABLED', 'web3': r'EXTERNAL_WEB3_\w+_ENABLED'}

    return {
        'anonymous': on('EXTERNAL_ANONYMOUS_USERS_ENABLED'), 'off': [name for name, pattern in others.items() if not on(pattern)],
        'site_url': get('SITE_URL'), 'redirects': [u for u in get('URI_ALLOW_LIST').split(',') if u],
        'autoconfirm': get('MAILER_AUTOCONFIRM') == 'true', 'secure_email_change': get('MAILER_SECURE_EMAIL_CHANGE_ENABLED') == 'true',
        'otp_length': int(get('MAILER_OTP_LENGTH', 6)), 'otp_seconds': int(get('MAILER_OTP_EXP', 3600)), 'mail_wait_ms': milliseconds(get('SMTP_MAX_FREQUENCY', '1s')),
        'min_password': int(get('PASSWORD_MIN_LENGTH', 6)), 'required': get('PASSWORD_REQUIRED_CHARACTERS'),
        'smtp_port': int(get('SMTP_PORT', 0)), 'sender': get('SMTP_ADMIN_EMAIL', 'admin@email.com'), 'sender_name': get('SMTP_SENDER_NAME', 'Admin'),
        **{name: mail(name) for name in MAILS},
    }


def mailpit(smtp, web):
    """The command of the mail catcher, after its SMTP port: `vivier` starts it when nothing listens there."""
    for folder, _, names in os.walk(os.path.expanduser('~/.supabase/cache/stack')):
        if folder.endswith('/bin') and 'mailpit' in names:
            return '\n'.join([str(smtp), folder + '/mailpit', '--listen', f'127.0.0.1:{web}', '--smtp', f'127.0.0.1:{smtp}', '--smtp-disable-rdns', ''])


def main(supabase, project, out):
    status = subprocess.run([supabase, 'stack', 'status', '--output-format', 'json'], cwd=project, capture_output=True, text=True).stdout
    if '"id"' not in status:
        sys.exit(__doc__)
    stack = re.search(r'"id":\s*"([0-9a-f]{64})"', status)[1]
    endpoints = {s['service']: s['endpoints'] for s in json.loads(status[status.index('{'):])['services']}
    args, env = find_postgres(stack)
    data = args[args.index('-D') + 1]
    instance = os.path.dirname(data)
    sockets = next(a.split('=', 1)[1] for a in args if a.startswith('unix_socket_directories='))
    owner = os.stat(data)

    for folder in ('home/tmp', 'sock', 'conf'):
        os.makedirs(f'{out}/{folder}')
    for name in ('postgresql.conf', 'pg_hba.conf'):
        text = open(f'{sockets}/{name}').read().replace(data, '../data')
        open(f'{out}/conf/{name}', 'w').write(text)
    api = endpoints['auth']['http']['url']
    wake(api + '/auth/v1/health')
    wake(api + '/rest/v1/')
    settings = {**auth_settings(api), **rest_settings(endpoints['database']['sql']['port'])}
    json.dump(settings, open(f'{out}/settings.json', 'w'), ensure_ascii=False)
    web = endpoints.get('mail', {}).get('http', {}).get('port')
    mail = settings['smtp_port'] and web and mailpit(settings['smtp_port'], web)
    if mail:
        open(f'{out}/mail', 'w').write(mail)

    # The server's own command, with this project's directories and port left open.
    command = ['/usr/bin/env', '-i', *(e for e in env if e.split('=')[0] not in ('PWD', 'SSL_CERT_FILE')), *args]
    for old, new in ((data, '@ROOT@/data'), (instance, '@ROOT@'), ('unix_socket_directories=' + sockets, 'unix_socket_directories=@ROOT@/sock'), (sockets, '@ROOT@/conf')):
        command = [a.replace(old, new) for a in command]
    command[command.index('-p') + 1] = '@PORT@'
    assert not any('\n' in a for a in command)
    open(f'{out}/args', 'w').write('\n'.join(command) + '\n')

    subprocess.run([supabase, 'stop'], cwd=project, check=True, capture_output=True)
    assert not os.path.exists(f'{data}/postmaster.pid'), 'Postgres did not stop'
    subprocess.run(['cp', '-a', '--reflink=auto', data, f'{out}/data'], check=True)
    if os.path.exists(f'{instance}/pgsodium_root.key'):
        shutil.copy(f'{instance}/pgsodium_root.key', out)
    if os.geteuid() == 0:
        subprocess.run(['chown', '-R', f'{owner.st_uid}:{owner.st_gid}', out], check=True)
    print('template ready:', out)


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2], os.path.abspath(sys.argv[3]))
