#!/usr/bin/env python3
"""Asks the same questions to the real Supabase and to Vivier, on copies of the demo project.

  compare.py record API MAILPIT FILE    write the answers of one of them
  compare.py diff REAL VIVIER           compare two such files; fails on a difference that is not listed below"""
import base64, json, re, sys, time, urllib.parse, uuid
from api import PASSWORD, PUBLISHABLE, SECRET, Api, address, challenge, claims, token_in, totp

# Differences that applications do not see, with the reason.
KNOWN = {
    'POST two rows as one object': 'no details',
    'POST upsert': '201 instead of 200',
    'POST rpc unknown': 'no details',
    'POST rpc with a wrong argument': 'no details',
    'GET embed unknown': 'no details',
    'GET filter on a table that is not embedded': 'wording',
    'GET broken logic': 'wording',
    'bad token': 'wording',
    'open it again': 'no body in the redirect',
    'admin creates': 'confirmed_at is shown',
    'admin lists': 'identities are shown',
    'remove as anyone': 'says that the file does not exist, not that it is out of reach',
}
ONE = 'application/vnd.pgrst.object+json'
PIXEL = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')
HEADERS = ('content-range', 'location', 'cache-control', 'x-total-count')


class Recorder:
    def __init__(self, api):
        self.api, self.answers = api, []

    def ask(self, name, *args, **kwargs):
        status, body, headers = self.api.send(*args, **kwargs)
        kind = (headers.get('content-type') or '').split(';')[0]
        if isinstance(body, bytes):
            body = body.decode('utf8', 'replace')
        self.note(name, [status, kind, body, {h: headers[h] for h in HEADERS if h in headers}])
        return body

    def note(self, name, answer):
        self.answers.append([name, answer])


def tables(r):
    T = '/rest/v1/todos'
    for query in (
        'limit=2', 'select=id,title&limit=3', 'select=t:title,id::text&limit=2', 'id=eq.4', 'id=gt.990&order=id.desc', 'id=in.(2,4,6)&select=title',
        'title=like.*99*&select=title&order=title', 'title=ilike.TASK%2010&select=title', 'owner=is.null&limit=1', 'owner=not.is.null&limit=1',
        'id=not.in.(2,4)&limit=2&select=title', 'title=in.("task 2","a,b")&select=title', 'id=gte.10&id=lte.14&select=title', 'limit=2&offset=5&select=title',
        'order=owner.asc.nullsfirst,id.desc&limit=2&select=title', 'or=(id.eq.2,and(id.gt.3,id.lt.7))&select=id', 'not.or=(id.gt.5,id.lt.3)&select=id',
        'id=eq.abc', 'nope=eq.1', 'select=nope', 'id=foo.1', "title=eq.x';drop table todos;--",
    ):
        r.ask('GET ' + query, 'GET', f'{T}?{query}')
    for name, query in {'broken logic': 'or=(foo)', 'embed one': 'select=id,lists(name)&id=eq.2', 'embed by column': 'select=id,l:list_id(name)&id=eq.2',
                        'embed inner with a filter': 'select=id,lists!inner(name)&lists.name=eq.list 3&limit=2', 'embed one to one': 'select=id,notes(body)&id=in.(2,30)',
                        'embed unknown': 'select=id,nope(x)', 'filter on a table that is not embedded': 'select=id&nope.x=eq.1'}.items():
        r.ask('GET ' + name, 'GET', f'{T}?{query}')
    for query in ('select=id,todos(id)&id=eq.1&todos.id=lt.30', 'select=details->rank,tag:details->tags->>0&order=details->rank.desc&limit=2', 'details->>rank=eq.3&select=name'):
        r.ask('GET lists ' + query, 'GET', f'/rest/v1/lists?{query}')
    r.ask('GET unknown table', 'GET', '/rest/v1/nope')
    r.ask('GET count', 'GET', f'{T}?select=title&limit=1&offset=3', prefer='count=exact')
    r.ask('HEAD count', 'HEAD', T, prefer='count=exact')
    r.ask('GET one object', 'GET', f'{T}?id=eq.4', accept=ONE)
    r.ask('GET no object', 'GET', f'{T}?id=eq.-1', accept=ONE)
    r.ask('GET without a key', 'GET', f'{T}?limit=1', key=None)
    r.ask('GET bad token', 'GET', f'{T}?limit=1', token='x.y.z')

    rows = {'key': SECRET, 'prefer': 'return=representation'}
    r.ask('POST refused by row-level security', 'POST', T, {'title': 'x'})
    r.ask('POST', 'POST', T, {'title': 's'}, **rows)
    r.ask('POST several', 'POST', T, [{'title': 'a', 'done': True}, {'title': 'b', 'done': False}], **rows)
    r.ask('POST minimal', 'POST', T, {'title': 'm'}, key=SECRET)
    r.ask('POST without a title', 'POST', T, {'done': True}, key=SECRET)
    r.ask('POST uneven rows', 'POST', T, [{'title': 'a'}, {'done': True}], key=SECRET)
    r.ask('POST one object', 'POST', T, {'title': 'one'}, accept=ONE, **rows)
    r.ask('POST two rows as one object', 'POST', T, [{'title': 'zz'}, {'title': 'zz'}], accept=ONE, **rows)
    r.ask('GET ... which left nothing', 'GET', f'{T}?title=eq.zz', key=SECRET)
    r.ask('POST upsert', 'POST', '/rest/v1/lists?on_conflict=name', {'name': 'list 1', 'details': {'rank': 0}}, key=SECRET, prefer='return=representation,resolution=merge-duplicates')
    r.ask('POST ignoring duplicates', 'POST', '/rest/v1/lists?on_conflict=name', {'name': 'list 1'}, key=SECRET, prefer='return=representation,resolution=ignore-duplicates')
    r.ask('POST duplicate', 'POST', '/rest/v1/lists', {'name': 'list 1'}, key=SECRET)
    r.ask('PATCH', 'PATCH', f'{T}?id=eq.4', {'title': 'task 4!'}, **rows)
    r.ask('PATCH minimal', 'PATCH', f'{T}?id=eq.4', {'title': 'task 4'}, key=SECRET)
    r.ask('PATCH without a filter', 'PATCH', T, {'done': False}, key=SECRET)
    r.ask('DELETE', 'DELETE', f'{T}?title=eq.m', **rows)
    r.ask('DELETE without a filter', 'DELETE', T, key=SECRET)

    F = '/rest/v1/rpc/'
    r.ask('POST rpc', 'POST', F + 'add', {'a': 1, 'b': 2})
    r.ask('POST rpc with a default', 'POST', F + 'add', {'a': 1})
    r.ask('POST rpc rows', 'POST', F + 'search?select=id&order=id&limit=2', {'word': '99'})
    r.ask('POST rpc one row', 'POST', F + 'first_list')
    r.ask('POST rpc null', 'POST', F + 'whoami')
    r.ask('POST rpc void', 'POST', F + 'touch')
    r.ask('POST rpc unknown', 'POST', F + 'nope')
    r.ask('POST rpc with a wrong argument', 'POST', F + 'add', {'z': 1})


def accounts(r):
    A = '/auth/v1/'
    password = {'password': PASSWORD}
    email = address('signup')
    r.ask('sign up', 'POST', A + 'signup', {'email': email, **password, 'data': {'name': 'É "q"'}})
    r.ask('sign in too early', 'POST', A + 'token?grant_type=password', {'email': email, **password})
    mail = r.api.mail(email)
    r.note('confirmation mail', [mail['Subject'], re.sub(r'\s+', ' ', mail['HTML'])])
    r.ask('sign up again at once', 'POST', A + 'signup', {'email': email, **password})
    use = {'type': 'signup', 'token_hash': token_in(mail)}
    session = r.ask('confirm', 'POST', A + 'verify', use)
    r.note('claims', claims(session['access_token']))
    r.ask('confirm again', 'POST', A + 'verify', use)
    r.ask('sign up with a taken address', 'POST', A + 'signup', {'email': email, **password})
    r.ask('weak password', 'POST', A + 'signup', {'email': address('weak'), 'password': 'a'})
    r.ask('bad address', 'POST', A + 'signup', {'email': 'nobody', **password})
    r.ask('sign in', 'POST', A + 'token?grant_type=password', {'email': email, **password})
    r.ask('wrong password', 'POST', A + 'token?grant_type=password', {'email': email, 'password': 'nope'})
    r.ask('unknown address', 'POST', A + 'token?grant_type=password', {'email': address('nobody'), **password})
    refresh = {'refresh_token': session['refresh_token']}
    r.ask('refresh', 'POST', A + 'token?grant_type=refresh_token', refresh)
    r.ask('refresh again at once', 'POST', A + 'token?grant_type=refresh_token', refresh)
    r.ask('refresh unknown', 'POST', A + 'token?grant_type=refresh_token', {'refresh_token': 'abcdefghijkl'})
    token = session['access_token']
    r.ask('user', 'GET', A + 'user', token=token)
    r.ask('user without a token', 'GET', A + 'user')
    r.ask('bad token', 'GET', A + 'user', token='x.y.z')
    r.ask('own row', 'POST', '/rest/v1/todos', {'title': 'mine'}, token=token, prefer='return=representation')
    r.ask('own rows only', 'GET', '/rest/v1/todos?select=title', token=token)
    r.ask('others are out of reach', 'PATCH', '/rest/v1/todos?id=eq.4', {'done': False}, token=token, prefer='return=representation')
    r.ask('change metadata', 'PUT', A + 'user', {'data': {'name': 'new'}}, token)
    r.ask('same password', 'PUT', A + 'user', password, token)

    verifier, site = 'v' * 50, 'http://localhost:3000/new-password'
    time.sleep(1.1)
    r.ask('forgotten password', 'POST', A + 'recover?redirect_to=' + site, {'email': email, 'code_challenge': challenge(verifier), 'code_challenge_method': 's256'})
    link = A + f'verify?type=recovery&redirect_to={site}&token=' + token_in(r.api.mail(email, 2))
    status, _, headers = r.api.send('GET', link)
    code = urllib.parse.parse_qs(urllib.parse.urlparse(headers['location']).query)['code'][0]
    r.note('open a link with PKCE', [status, headers['location'].split('?')[0]])
    r.ask('open it again', 'GET', link)
    r.ask('wrong verifier', 'POST', A + 'token?grant_type=pkce', {'auth_code': code, 'code_verifier': 'w' * 50})
    r.ask('exchange the code', 'POST', A + 'token?grant_type=pkce', {'auth_code': code, 'code_verifier': verifier})
    r.ask('exchange it again', 'POST', A + 'token?grant_type=pkce', {'auth_code': code, 'code_verifier': verifier})
    r.ask('forgotten password, unknown address', 'POST', A + 'recover', {'email': address('nobody')})

    email = address('code')
    r.ask('code without an account', 'POST', A + 'otp', {'email': email, 'create_user': False})
    r.ask('code', 'POST', A + 'otp', {'email': email})
    code = re.search(r'\b\d{6}\b', re.sub('<[^>]+>', ' ', r.api.mail(email)['HTML']))[0]
    r.ask('wrong code', 'POST', A + 'verify', {'email': email, 'type': 'email', 'token': f'{(int(code) + 1) % 10**6:06}'})
    token = r.ask('right code', 'POST', A + 'verify', {'email': email, 'type': 'email', 'token': code})['access_token']

    new = address('new')
    r.ask('change address', 'PUT', A + 'user', {'email': new}, token)
    r.ask('confirm the new one', 'POST', A + 'verify', {'type': 'email_change', 'token_hash': token_in(r.api.mail(new))})
    r.ask('confirm the old one', 'POST', A + 'verify', {'type': 'email_change', 'token_hash': token_in(r.api.mail(email, 2))})
    r.ask('sign out', 'POST', A + 'logout', token=token)
    r.ask('user after signing out', 'GET', A + 'user', token=token)


def administrators(r):
    A = '/auth/v1/admin/'
    email = address('admin')
    r.ask('admin without the key', 'GET', A + 'users')
    user = r.ask('admin creates', 'POST', A + 'users', {'email': email, 'password': PASSWORD, 'email_confirm': True, 'user_metadata': {'a': 1}, 'app_metadata': {'b': 2}}, key=SECRET)
    U = f"{A}users/{user['id']}"
    r.ask('admin creates twice', 'POST', A + 'users', {'email': email, 'password': PASSWORD}, key=SECRET)
    r.ask('admin reads', 'GET', U, key=SECRET)
    r.ask('admin reads nobody', 'GET', f'{A}users/{uuid.uuid4()}', key=SECRET)
    r.ask('admin lists', 'GET', A + 'users?page=1&per_page=2', key=SECRET)
    r.ask('admin changes', 'PUT', U, {'user_metadata': {'c': 3}, 'app_metadata': {'role': 'x'}}, key=SECRET)
    r.ask('admin bans', 'PUT', U, {'ban_duration': '24h'}, key=SECRET)
    r.ask('sign in while banned', 'POST', '/auth/v1/token?grant_type=password', {'email': email, 'password': PASSWORD})
    r.ask('admin lifts the ban', 'PUT', U, {'ban_duration': 'none'}, key=SECRET)
    for kind, to in (('magiclink', email), ('recovery', email), ('invite', address('invited')), ('signup', address('new')), ('magiclink', address('new')), ('invite', email)):
        body = {'type': kind, 'email': to, 'password': PASSWORD, 'redirect_to': 'http://localhost:3000/in'}
        r.ask(f"link: {kind} for {'a known' if to == email else 'a new'} address", 'POST', A + 'generate_link', body, key=SECRET)
    to = address('invited')
    r.ask('invite', 'POST', '/auth/v1/invite', {'email': to, 'data': {'x': 1}}, key=SECRET)
    r.ask('admin deletes', 'DELETE', U, {}, key=SECRET)
    r.ask('admin deletes again', 'DELETE', U, {}, key=SECRET)


def second_factors(r):
    A = '/auth/v1/factors'
    email, uid = r.api.user()
    token = r.api.login(email)['access_token']
    factor = r.ask('enrol', 'POST', A, {'factor_type': 'totp', 'friendly_name': 'phone', 'issuer': 'demo'}, token)
    r.ask('enrol the same name', 'POST', A, {'factor_type': 'totp', 'friendly_name': 'phone'}, token)
    F, secret = f"{A}/{factor['id']}", factor['totp']['secret']
    asked = r.ask('challenge', 'POST', F + '/challenge', {}, token)['id']
    r.ask('wrong factor code', 'POST', F + '/verify', {'challenge_id': asked, 'code': '000000'}, token)
    session = r.ask('right factor code', 'POST', F + '/verify', {'challenge_id': asked, 'code': totp(secret)}, token)
    r.note('claims with two factors', claims(session['access_token']))
    strong = session['access_token']
    r.ask('challenge used twice', 'POST', F + '/verify', {'challenge_id': asked, 'code': totp(secret)}, strong)
    r.ask('refresh with two factors', 'POST', '/auth/v1/token?grant_type=refresh_token', {'refresh_token': session['refresh_token']})
    r.ask('admin lists factors', 'GET', f'/auth/v1/admin/users/{uid}/factors', key=SECRET)
    weak = r.api.login(email)['access_token']
    r.ask('remove with one factor', 'DELETE', F, token=weak)
    r.ask('change password with one factor', 'PUT', '/auth/v1/user', {'password': 'Another-horse-9'}, weak)
    r.ask('remove with two factors', 'DELETE', F, token=strong)


def files(r):
    S = '/storage/v1/object/'
    email, uid = r.api.user()
    token = r.api.login(email)['access_token']
    image = {'raw': PIXEL, 'content_type': 'image/png', 'token': token}
    r.ask('upload', 'POST', f'{S}pictures/{uid}/a.png', cache_control='max-age=3600', **image)
    r.ask('upload twice', 'POST', f'{S}pictures/{uid}/a.png', **image)
    r.ask('upload over it', 'POST', f'{S}pictures/{uid}/a.png', x_upsert='true', **image)
    r.ask('upload for somebody else', 'POST', f'{S}pictures/{uuid.uuid4()}/a.png', **image)
    r.ask('upload to no bucket', 'POST', f'{S}nope/{uid}/a.png', **image)
    r.ask('upload another type', 'POST', f'{S}pictures/{uid}/a.txt', raw=b'x', content_type='text/plain', token=token)
    r.ask('upload too much', 'POST', f'{S}pictures/{uid}/b.png', raw=bytes(1000001), content_type='image/png', token=token)
    form = b'--x\r\nContent-Disposition: form-data; name="cacheControl"\r\n\r\n60\r\n--x\r\nContent-Disposition: form-data; name=""; filename="c"\r\nContent-Type: text/plain\r\n\r\nhello\r\n--x--\r\n'
    r.ask('upload a form', 'POST', f'{S}papers/{uid}/sub/c.txt', raw=form, content_type='multipart/form-data; boundary=x', token=token)
    r.ask('read', 'GET', f'{S}papers/{uid}/sub/c.txt', token=token)
    r.ask('read as anyone', 'GET', f'{S}papers/{uid}/sub/c.txt')
    r.ask('read a public file', 'GET', f'{S}public/pictures/{uid}/a.png')
    r.ask('read a private file as public', 'GET', f'{S}public/papers/{uid}/sub/c.txt')
    r.ask('list a folder', 'POST', f'{S}list/papers', {'prefix': uid, 'sortBy': {'column': 'name', 'order': 'asc'}}, token)
    r.ask('list files', 'POST', f'{S}list/papers', {'prefix': f'{uid}/sub'}, token)
    r.ask('remove several', 'DELETE', f'{S}papers', {'prefixes': [f'{uid}/sub/c.txt', 'none']}, token)
    r.ask('remove as anyone', 'DELETE', f'{S}pictures/{uid}/a.png', {})
    r.ask('remove', 'DELETE', f'{S}pictures/{uid}/a.png', {}, token)
    r.ask('read what is gone', 'GET', f'{S}public/pictures/{uid}/a.png')


VOLATILE = {'access_token', 'refresh_token', 'expires_at', 'exp', 'iat', 'timestamp', 'iss', 'hashed_token', 'email_otp', 'secret', 'uri', 'qr_code',
            'version', 'action_link', 'eTag', 'last_challenged_at'}


def normal(x, key=''):
    """An answer without what differs from one run to the next."""
    if key in VOLATILE:
        return '*'
    if isinstance(x, dict):
        return {k: normal(v, k) for k, v in x.items()}
    if isinstance(x, list):
        return [normal(v) for v in x]
    if key == 'id' and isinstance(x, int) and x > 1000:
        return 'new id'
    if not isinstance(x, str):
        return x
    for pattern, mark in ((r'\d{4}-\d\d-\d\d[T ][\d:.]+(Z|\+00:00)?', 'DATE'), (r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{22}', 'UUID'), (r'-[0-9a-f]{12}@', '-X@'),
                          (r'(pkce_)?[0-9a-f]{56}', 'HASH'), (r'\b\d{6}\b', 'CODE'), (r'127\.0\.0\.1:\d+', 'HOST'), (r'(token|refresh_token|expires_at)=[^&#]*', r'\1=*'),
                          (r'^Failing row contains.*', 'Failing row')):
        x = re.sub(pattern, mark, x)
    return x


def where(real, ours, path=''):
    """The places where two answers differ."""
    if isinstance(real, dict) and isinstance(ours, dict):
        return [w for k in sorted({*real, *ours}) for w in where(real.get(k, 'absent'), ours.get(k, 'absent'), f'{path}.{k}')]
    if isinstance(real, list) and isinstance(ours, list) and len(real) == len(ours):
        return [w for i, pair in enumerate(zip(real, ours)) for w in where(*pair, f'{path}[{i}]')]
    return [] if real == ours else [f'{path}: real {str(real)[:160]!r}, vivier {str(ours)[:160]!r}']


def diff(real, ours):
    same, unexpected = 0, 0
    assert [a[0] for a in real] == [b[0] for b in ours], 'the two files do not ask the same questions'
    for (name, a), (_, b) in zip(real, ours):
        places = where(normal(a), normal(b))
        if not places:
            same += 1
            continue
        reason = KNOWN.get(name)
        unexpected += not reason
        print(f"{'known' if reason else 'DIFFERENT'}  {name}" + (f' ({reason})' if reason else ''), *(places if not reason else []), sep='\n    ')
    print(f'{same} of {len(real)} answers are the same, {len(real) - same - unexpected} differ as expected, {unexpected} differ unexpectedly')
    return unexpected


if __name__ == '__main__':
    if len(sys.argv) == 5 and sys.argv[1] == 'record':
        recorder = Recorder(Api(*sys.argv[2:4]))
        for part in (tables, accounts, administrators, second_factors, files):
            part(recorder)
        json.dump(recorder.answers, open(sys.argv[4], 'w'))
    elif len(sys.argv) == 4 and sys.argv[1] == 'diff':
        sys.exit(diff(*(json.load(open(f)) for f in sys.argv[2:4])) > 0)
    else:
        sys.exit(__doc__)
