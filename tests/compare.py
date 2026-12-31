#!/usr/bin/env python3
"""Asks the same questions to the real Supabase and to Vivier, on copies of the demo project.

  compare.py record API MAILPIT FILE    write the answers of one of them
  compare.py diff REAL VIVIER           compare two such files; fails on a difference that is not listed below"""
import base64, json, re, sys, time, urllib.parse, uuid
from api import PASSWORD, PUBLISHABLE, SECRET, Api, address, challenge, claims, token_in, totp

# Differences that applications do not see, with the reason.
KNOWN = {
    'GET broken logic': 'wording',
    'bad token': 'wording',
    'bucket with a bad size': 'wording',
    'bucket too big': 'wording',
    'open it again': 'no body in the redirect',
    'admin creates': 'confirmed_at is shown',
    'admin lists': 'identities are shown',
    'remove as anyone': 'says that the file does not exist, not that it is out of reach',
}
ONE = 'application/vnd.pgrst.object+json'
PIXEL = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')
HEADERS = ('content-range', 'location', 'cache-control', 'x-total-count', 'content-disposition')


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
    for name, query in {'two levels': 'todos?select=id,lists(name,todos(id))&id=eq.2&lists.todos.order=id&lists.todos.limit=2', 'spread': 'todos?select=id,...lists(list:name)&id=eq.2',
                        'spread a list': 'lists?select=name,...todos(ids:id)&todos.id=lt.30&id=eq.1', 'only with rows inside': 'lists?select=name,todos()&todos=not.is.null',
                        'order by a related table': 'todos?select=id,lists(name)&order=lists(name).desc,id&limit=3', 'aggregates are off': 'todos?select=count()',
                        'any of': 'todos?title=like(any).%7Btask 1,task 2%7D&select=title', 'distinct': 'todos?id=isdistinct.2&limit=1&order=id', 'words': 'todos?title=fts(simple).99&select=title',
                        'contains': 'lists?select=name&details=cs.%7B"rank":3%7D', 'pattern': 'todos?title=match.99$&select=title&order=id', 'cast': 'todos?select=id::text&id=eq.2',
                        'another schema': 'todos'}.items():
        r.ask('GET ' + name, 'GET', '/rest/v1/' + query, **({'accept_profile': 'private'} if name == 'another schema' else {}))
    r.ask('GET as CSV', 'GET', f'{T}?select=id,title&limit=2&order=id', accept='text/csv')
    r.ask('GET past the end', 'GET', f'{T}?offset=100000', prefer='count=exact')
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
    r.ask('PATCH an unknown column', 'PATCH', f'{T}?id=eq.4', {'nope': 1}, key=SECRET)
    r.ask('PATCH too many', 'PATCH', f'{T}?id=lt.10', {'done': True}, key=SECRET, prefer='handling=strict,max-affected=1')
    r.ask('POST with defaults', 'POST', f'{T}?columns=title,done', [{'title': 'd1'}, {'title': 'd2', 'done': True}], key=SECRET, prefer='return=representation,missing=default,count=exact')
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
    r.ask('GET rpc', 'GET', F + 'add?a=1&b=2')
    r.ask('GET rpc rows', 'GET', F + 'search?word=99&select=id&id=gt.100&order=id&limit=2', prefer='count=exact')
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
    other = r.api.login(email)['access_token']
    r.ask('new password', 'PUT', A + 'user', {'password': PASSWORD + '!'}, token)
    r.ask('session that changed it', 'GET', A + 'user', token=token)
    r.ask('other session after a new password', 'GET', A + 'user', token=other)
    email = address('forgetful')
    r.api.send('POST', A + 'admin/users', {'email': email, 'password': PASSWORD, 'email_confirm': True}, key=SECRET)

    verifier, site = 'v' * 50, 'http://localhost:3000/new-password'
    time.sleep(1.1)
    r.ask('forgotten password', 'POST', A + 'recover?redirect_to=' + site, {'email': email, 'code_challenge': challenge(verifier), 'code_challenge_method': 's256'})
    link = A + f'verify?type=recovery&redirect_to={site}&token=' + token_in(r.api.mail(email))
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


def visitors(r):
    A = '/auth/v1/'
    session = r.ask('sign in without an account', 'POST', A + 'signup', {'data': {'theme': 'dark'}})
    token = session['access_token']
    r.note('claims without an account', claims(token))
    r.ask('own row without an account', 'POST', '/rest/v1/todos', {'title': 'mine'}, token=token, prefer='return=representation')
    r.ask('password without an address', 'PUT', A + 'user', {'password': PASSWORD}, token)
    r.ask('reauthenticate without an address', 'GET', A + 'reauthenticate', token=token)
    email = address('visitor')
    r.ask('give an address', 'PUT', A + 'user', {'email': email}, token)
    r.ask('confirm it', 'POST', A + 'verify', {'type': 'email_change', 'token_hash': token_in(r.api.mail(email))})
    r.ask('then a password', 'PUT', A + 'user', {'password': PASSWORD}, token)
    r.ask('and sign in with them', 'POST', A + 'token?grant_type=password', {'email': email, 'password': PASSWORD})
    r.ask('sign in with a wallet', 'POST', A + 'token?grant_type=web3', {'chain': 'solana', 'message': 'x', 'signature': 'y'})
    r.ask('sign in with SSO', 'POST', A + 'sso', {'domain': 'example.com'})
    r.ask('link an identity', 'GET', A + 'user/identities/authorize?provider=google', token=token)
    r.ask('code for a bad number', 'POST', A + 'verify', {'phone': 'x', 'type': 'sms', 'token': '123456'})
    r.ask('code for an unknown number', 'POST', A + 'verify', {'phone': '+33612345678', 'type': 'sms', 'token': '123456'})
    for bad in ('a@b..c', 'xx:;x@x.x', '@b.c', 'a b@c.d', 'a@-b.c'):
        r.ask('address ' + bad, 'POST', A + 'signup', {'email': bad, 'password': PASSWORD})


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
    token = r.api.login(email)['access_token']
    r.ask('admin changes the password', 'PUT', U, {'password': PASSWORD}, key=SECRET)
    r.ask('session after that', 'GET', '/auth/v1/user', token=token)
    r.ask('admin bans', 'PUT', U, {'ban_duration': '24h'}, key=SECRET)
    r.ask('sign in while banned', 'POST', '/auth/v1/token?grant_type=password', {'email': email, 'password': PASSWORD})
    r.ask('admin lifts the ban', 'PUT', U, {'ban_duration': 'none'}, key=SECRET)
    for kind, to in (('magiclink', email), ('recovery', email), ('invite', address('invited')), ('signup', address('new')), ('magiclink', address('new')), ('invite', email)):
        body = {'type': kind, 'email': to, 'password': PASSWORD, 'redirect_to': 'http://localhost:3000/in'}
        r.ask(f"link: {kind} for {'a known' if to == email else 'a new'} address", 'POST', A + 'generate_link', body, key=SECRET)
    for kind in ('email_change_new', 'email_change_current', 'nonsense'):
        r.ask('link: ' + kind, 'POST', A + 'generate_link', {'type': kind, 'email': email, 'new_email': address('changed')}, key=SECRET)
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


def buckets(r):
    B, S = '/storage/v1/bucket', '/storage/v1/object/'
    admin = {'key': SECRET}
    r.ask('bucket', 'POST', B, {'name': 'new', 'public': False, 'file_size_limit': '1MB', 'allowed_mime_types': ['text/*']}, **admin)
    r.ask('bucket twice', 'POST', B, {'name': 'new'}, **admin)
    r.ask('bucket as anyone', 'POST', B, {'name': 'mine'})
    r.ask('bucket with a bad name', 'POST', B, {'name': 'a/b'}, **admin)
    r.ask('bucket with a bad size', 'POST', B, {'name': 'big', 'file_size_limit': 'x'}, **admin)
    r.ask('bucket too big', 'POST', B, {'name': 'big', 'file_size_limit': '1TB'}, **admin)
    r.ask('bucket without a name', 'POST', B, {}, **admin)
    r.ask('bucket details', 'GET', B + '/new', **admin)
    r.ask('bucket unknown', 'GET', B + '/nope', **admin)
    r.ask('buckets', 'GET', B + '?sortColumn=name&sortOrder=desc', **admin)
    r.ask('buckets as anyone', 'GET', B)
    r.ask('change a bucket', 'PUT', B + '/new', {'public': True, 'file_size_limit': None}, **admin)
    r.ask('changed bucket', 'GET', B + '/new', **admin)
    r.ask('change an unknown bucket', 'PUT', B + '/nope', {'public': True}, **admin)

    text = {'raw': b'hello world', 'content_type': 'text/plain', **admin}
    for name in ('a.txt', 'b c.txt', 'sub/d.txt', 'sub/deep/e.txt', 'z?.txt'):
        r.ask('write ' + name, 'POST', f'{S}new/{urllib.parse.quote(name)}', **text)
    r.ask('write with metadata', 'POST', S + 'new/meta.txt', x_metadata=base64.b64encode(b'{"a":"b"}').decode(), cache_control='max-age=60', **text)
    r.ask('write a bad name', 'POST', S + 'new/a%5Eb.txt', **text)
    r.ask('info', 'GET', S + 'info/new/meta.txt', **admin)
    r.ask('info of a public file', 'GET', S + 'info/public/new/meta.txt')
    r.ask('info of nothing', 'GET', S + 'info/new/none', **admin)
    r.ask('head', 'HEAD', S + 'new/meta.txt', **admin)
    r.ask('head of nothing', 'HEAD', S + 'new/none', **admin)
    r.ask('part of a file', 'GET', S + 'new/a.txt', range='bytes=6-', **admin)
    r.ask('download', 'GET', S + 'public/new/a.txt?download')
    r.ask('download as', 'GET', S + 'public/new/a.txt?download=my%20f%C3%A9.txt')
    for name, body in {'pages': {}, 'pages in a folder': {'prefix': 'sub/', 'with_delimiter': True}, 'pages with folders': {'with_delimiter': True, 'limit': 2},
                       'pages by date': {'limit': 1, 'sortBy': {'column': 'created_at', 'order': 'desc'}}, 'pages by name': {'limit': 3, 'sortBy': {'column': 'name', 'order': 'desc'}}}.items():
        page = r.ask(name, 'POST', S + 'list-v2/new', body, **admin)
        if page.get('hasNext'):
            r.ask(name + ', next', 'POST', S + 'list-v2/new', {**body, 'cursor': page['nextCursor']}, **admin)
    r.ask('copy', 'POST', S + 'copy', {'bucketId': 'new', 'sourceKey': 'meta.txt', 'destinationKey': 'copy.txt'}, **admin)
    r.ask('copy over it', 'POST', S + 'copy', {'bucketId': 'new', 'sourceKey': 'a.txt', 'destinationKey': 'copy.txt'}, **admin)
    r.ask('copy with changes', 'POST', S + 'copy', {'bucketId': 'new', 'sourceKey': 'meta.txt', 'destinationKey': 'copy2.txt', 'copyMetadata': False, 'metadata': {'cacheControl': 'max-age=5'}}, **admin)
    r.ask('copy nothing', 'POST', S + 'copy', {'bucketId': 'new', 'sourceKey': 'none', 'destinationKey': 'copy3.txt'}, **admin)
    r.ask('copy to no bucket', 'POST', S + 'copy', {'bucketId': 'new', 'sourceKey': 'a.txt', 'destinationBucket': 'nope', 'destinationKey': 'a.txt'}, **admin)
    r.ask('copy as anyone', 'POST', S + 'copy', {'bucketId': 'new', 'sourceKey': 'a.txt', 'destinationKey': 'copy4.txt'})
    r.ask('move', 'POST', S + 'move', {'bucketId': 'new', 'sourceKey': 'copy.txt', 'destinationKey': 'moved/copy.txt'}, **admin)
    r.ask('move over a file', 'POST', S + 'move', {'bucketId': 'new', 'sourceKey': 'copy2.txt', 'destinationKey': 'a.txt'}, **admin)
    r.ask('move nothing', 'POST', S + 'move', {'bucketId': 'new', 'sourceKey': 'copy.txt', 'destinationKey': 'b'}, **admin)
    r.ask('read what moved', 'GET', S + 'new/moved/copy.txt', **admin)

    link = r.ask('sign a link', 'POST', S + 'sign/papers/none', {'expiresIn': 60}, **admin)
    link = r.ask('sign a real link', 'POST', S + 'sign/new/z%3F.txt', {'expiresIn': 60}, **admin)['signedURL']
    r.ask('open the link', 'GET', '/storage/v1' + link)
    r.ask('open it for another file', 'GET', '/storage/v1' + link.replace('z%3F.txt', 'a.txt'))
    r.ask('open a broken link', 'GET', '/storage/v1' + link[:-3] + 'abc')
    r.ask('open a link without a token', 'GET', '/storage/v1' + link.split('?')[0])
    r.ask('sign several', 'POST', S + 'sign/new', {'expiresIn': 60, 'paths': ['a.txt', 'none']}, **admin)
    r.ask('sign for no time', 'POST', S + 'sign/new/a.txt', {'expiresIn': 0}, **admin)
    link = r.ask('sign an upload', 'POST', S + 'upload/sign/new/up.txt', {}, **admin)['url']
    r.ask('sign an upload as anyone', 'POST', S + 'upload/sign/new/up2.txt', {})
    r.ask('sign an upload over a file', 'POST', S + 'upload/sign/new/a.txt', {}, **admin)
    r.ask('upload with the link', 'PUT', '/storage/v1' + link, raw=b'up', content_type='text/plain')
    r.ask('upload again', 'PUT', '/storage/v1' + link, raw=b'up', content_type='text/plain')
    r.ask('read with an upload link', 'GET', '/storage/v1' + link.replace('upload/', ''))

    r.ask('delete a full bucket', 'DELETE', B + '/new', {}, **admin)
    r.ask('empty an unknown bucket', 'POST', B + '/nope/empty', {}, **admin)
    r.ask('empty', 'POST', B + '/new/empty', {}, **admin)
    for _ in range(100):  # the real service empties a bucket later
        if not r.api.send('POST', S + 'list/new', {'prefix': ''}, **admin)[1]:
            break
        time.sleep(.1)
    r.ask('delete a bucket', 'DELETE', B + '/new', {}, **admin)
    r.ask('delete it again', 'DELETE', B + '/new', {}, **admin)


VOLATILE = {'access_token', 'refresh_token', 'expires_at', 'exp', 'iat', 'timestamp', 'iss', 'hashed_token', 'email_otp', 'secret', 'uri', 'qr_code',
            'version', 'action_link', 'eTag', 'etag', 'token', 'nextCursor', 'last_challenged_at'}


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
    for pattern, mark in ((r'\d{4}-\d\d-\d\dT[\d:]+\.\d{3}Z', 'JS DATE'), (r'\d{4}-\d\d-\d\d[T ][\d:.]+(Z|\+00:00)?', 'DATE'), (r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{22}', 'UUID'), (r'-[0-9a-f]{12}@', '-X@'),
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
        for part in (tables, accounts, visitors, administrators, second_factors, files, buckets):
            part(recorder)
        json.dump(recorder.answers, open(sys.argv[4], 'w'))
    elif len(sys.argv) == 4 and sys.argv[1] == 'diff':
        sys.exit(diff(*(json.load(open(f)) for f in sys.argv[2:4])) > 0)
    else:
        sys.exit(__doc__)
