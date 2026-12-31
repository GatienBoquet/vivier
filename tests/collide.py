#!/usr/bin/env python3
"""Does each one-time action many times at once, and checks that it counts once.

  collide.py API MAILPIT [PROJECT_DIR]    a copy of the demo project, which this fills with accounts"""
import collections, os, sys, threading, uuid
from api import PASSWORD, SECRET, Api, address, challenge, token_in, totp

TIMES = 16
api = Api(*sys.argv[1:3])
folder = sys.argv[3] + '/files' if len(sys.argv) > 3 else None
failures = 0


def together(act, times=TIMES):
    """Runs `act(0)`, `act(1)`, ... at the same moment, and returns their results."""
    gate, results = threading.Barrier(times), [None] * times

    def run(i):
        gate.wait()
        results[i] = act(i)
    threads = [threading.Thread(target=run, args=(i,)) for i in range(times)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def statuses(answers):
    return dict(collections.Counter(a[0] for a in answers))


def check(name, round_, rounds=5):
    """`round_` returns whether all is well, and what it saw."""
    global failures
    for _ in range(rounds):
        ok, seen = round_()
        if not ok:
            failures += 1
            print(f'WRONG  {name}: {seen}')
            return
    print(f'ok     {name}')


def once(answers, others=(403, 404, 422)):
    seen = statuses(answers)
    return seen.pop(200, 0) == 1 and all(s in others for s in seen), statuses(answers)


def link(email, kind='magiclink'):
    return api.send('POST', '/auth/v1/admin/generate_link', {'type': kind, 'email': email}, key=SECRET)[1]


def one_link():
    token = link(api.user()[0])['hashed_token']
    return once(together(lambda _: api.send('POST', '/auth/v1/verify', {'type': 'magiclink', 'token_hash': token})))


def one_code():
    email = api.user()[0]
    code = link(email)['email_otp']
    return once(together(lambda _: api.send('POST', '/auth/v1/verify', {'type': 'email', 'email': email, 'token': code})))


def one_link_in_browsers():
    token = link(api.user()[0])['hashed_token']
    answers = together(lambda _: api.send('GET', f'/auth/v1/verify?type=magiclink&token={token}'))
    sessions = sum('access_token=' in a[2]['location'] for a in answers)
    return sessions == 1 and statuses(answers) == {303: TIMES}, (sessions, statuses(answers))


def one_pkce_link():
    email, verifier = api.user()[0], uuid.uuid4().hex * 2
    api.send('POST', '/auth/v1/recover', {'email': email, 'code_challenge': challenge(verifier), 'code_challenge_method': 's256'})
    token = token_in(api.mail(email))
    answers = together(lambda _: api.send('GET', f'/auth/v1/verify?type=recovery&token={token}'))
    codes = [a[2]['location'].split('code=')[1] for a in answers if '?code=' in a[2]['location']]
    if len(codes) != 1:
        return False, codes
    return once(together(lambda _: api.send('POST', '/auth/v1/token?grant_type=pkce', {'auth_code': codes[0], 'code_verifier': verifier})))


def one_sign_up():
    email = address('signup')
    return once(together(lambda _: api.send('POST', '/auth/v1/signup', {'email': email, 'password': PASSWORD})), (422, 429))


def one_refresh_token():
    token = api.login(api.user()[0])['refresh_token']
    answers = together(lambda _: api.send('POST', '/auth/v1/token?grant_type=refresh_token', {'refresh_token': token}))
    tokens = {a[1].get('refresh_token') for a in answers}
    return statuses(answers) == {200: TIMES} and len(tokens) == 1, (statuses(answers), len(tokens))


def one_mail():
    email = api.user()[0]
    return once(together(lambda _: api.send('POST', '/auth/v1/recover', {'email': email})), (429,))


def enrol():
    token = api.login(api.user()[0])['access_token']
    factor = api.send('POST', '/auth/v1/factors', {'factor_type': 'totp', 'friendly_name': 'x'}, token)[1]
    path = f"/auth/v1/factors/{factor['id']}"
    asked = api.send('POST', path + '/challenge', {}, token)[1]['id']
    return factor['totp']['secret'], lambda code: api.send('POST', path + '/verify', {'challenge_id': asked, 'code': code}, token)


def one_challenge():
    secret, verify = enrol()
    code = totp(secret)
    return once(together(lambda _: verify(code)))


def ten_guesses():
    _, verify = enrol()
    seen = statuses(together(lambda i: verify(f'{i:06}'), 40))
    return seen == {422: 10, 429: 30}, seen


def both_addresses():
    old, new = api.user()[0], address('new')
    token = api.login(old)['access_token']
    api.send('PUT', '/auth/v1/user', {'email': new}, token)
    seen = []
    for to in (new, old):
        link_token = token_in(api.mail(to))
        together(lambda _: api.send('GET', f'/auth/v1/verify?type=email_change&token={link_token}'))
        seen.append(api.send('GET', '/auth/v1/user', token=token)[1]['email'])
    return seen == [old, new], seen


def no_mix():
    """Connections are shared: nobody may be taken for the person before them."""
    people = [api.user() for _ in range(TIMES)]
    tokens = [api.login(email)['access_token'] for email, _ in people]

    def look(i):
        for _ in range(40):
            if api.send('GET', '/auth/v1/user', token=tokens[i])[1]['id'] != people[i][1]:
                return False
            if api.send('POST', '/rest/v1/rpc/whoami', token=tokens[i])[1] != people[i][1]:
                return False
        return True
    seen = together(look)
    return all(seen), seen


def upload(path, i, **headers):
    return api.send('POST', f'/storage/v1/object/pictures/{path}', raw=PICTURES[i], key=SECRET, content_type='image/png', **headers)


PICTURES = [bytes([128 + i]) * (200_000 + i) for i in range(TIMES)]


def replaced_while_read():
    path, stop, reads = f'{uuid.uuid4()}.png', threading.Event(), []
    upload(path, 0)
    before = len(os.listdir(folder)) if folder else 0

    def read():
        while not stop.is_set():
            status, content, _ = api.send('GET', f'/storage/v1/object/pictures/{path}', key=SECRET)
            reads.append(status == 200 and content in PICTURES)
    readers = [threading.Thread(target=read) for _ in range(3)]
    for reader in readers:
        reader.start()
    answers = [a for _ in range(5) for a in together(lambda i: upload(path, i, x_upsert='true'))]
    stop.set()
    for reader in readers:
        reader.join()
    left = len(os.listdir(folder)) - before if folder else 0
    return statuses(answers) == {200: 80} and all(reads) and left == 0, (statuses(answers), all(reads), left)


def one_new_file():
    path = f'{uuid.uuid4()}.png'
    return once(together(lambda i: upload(path, i)), (400,))


def new_file_replaced():
    path = f'{uuid.uuid4()}.png'
    seen = statuses(together(lambda i: upload(path, i, x_upsert='true')))
    return seen == {200: TIMES}, seen


def vanishing_account():
    email, uid = api.user()
    token, path = api.login(email)['access_token'], f'/auth/v1/admin/users/{uid}'
    acts = [
        lambda: api.send('DELETE', path, key=SECRET), lambda: api.send('GET', path, key=SECRET), lambda: api.send('GET', path + '/factors', key=SECRET),
        lambda: api.send('PUT', path, {'user_metadata': {'a': 1}}, key=SECRET), lambda: api.send('GET', '/auth/v1/user', token=token),
        lambda: api.send('PUT', '/auth/v1/user', {'data': {'a': 1}}, token), lambda: api.send('POST', '/auth/v1/recover', {'email': email}),
        lambda: api.send('GET', '/auth/v1/reauthenticate', token=token),
    ]
    seen = statuses(together(lambda i: acts[i % len(acts)]()))
    return 0 not in seen and 500 not in seen, seen


check('one link opens one session', one_link)
check('one code opens one session', one_code)
check('one link opened in many browsers opens one session', one_link_in_browsers)
check('one PKCE link gives one code, which opens one session', one_pkce_link)
check('one address signs up once', one_sign_up)
check('one refresh token gives everybody the same new one', one_refresh_token)
check('one mail leaves', one_mail)
check('one second-factor challenge is used once', one_challenge)
check('forty guesses at once get ten tries', ten_guesses)
check('a change of address waits for both links', both_addresses)
check('people only see themselves', no_mix, rounds=1)
check('a file replaced while it is read is always whole, and nothing is left over', replaced_while_read, rounds=3)
check('one new file is created once', one_new_file)
check('a new file can be replaced at once', new_file_replaced)
check('the server survives an account that vanishes', vanishing_account, rounds=40)
sys.exit(failures > 0)
