"""What the tests share: requests to a local Supabase API, its public keys, mails and authenticator codes."""
import base64, hashlib, hmac, json, struct, time, urllib.error, urllib.parse, urllib.request, uuid

# Every local Supabase project has these keys. They are public.
PUBLISHABLE = 'sb_publishable_ACJWlzQHlZjBrEguHvfOxg_3BJgxAaH'
SECRET = 'sb_secret_N7UND0UgjKTVK-Uodkm0Hg_xSvEMPvz'
PASSWORD = 'Correct-horse-9'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


opener = urllib.request.build_opener(NoRedirect)


class Api:
    def __init__(self, url, mail):
        self.url, self.mail_url = url, mail

    def send(self, method, path, body=None, token=None, key=PUBLISHABLE, raw=None, **headers):
        """Returns the status, the decoded body and the headers. Status 0 means that the server is gone."""
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + urllib.parse.quote(path, safe="/?&=%.,():*'-!$"), method=method, data=data)
        request.add_header('content-type', 'application/json')
        if key:
            request.add_header('apikey', key)
        if token or key == SECRET:
            request.add_header('authorization', f'Bearer {token or key}')
        for name, value in headers.items():
            request.add_header(name.replace('_', '-'), value)
        try:
            answer = opener.open(request, timeout=60)
        except urllib.error.HTTPError as error:
            answer = error
        except OSError:
            return 0, None, {}
        content = answer.read()
        try:
            content = json.loads(content) if content else None
        except ValueError:
            pass
        return answer.status, content, answer.headers

    def user(self):
        """A new confirmed account: its address and id."""
        email = address('user')
        status, user, _ = self.send('POST', '/auth/v1/admin/users', {'email': email, 'password': PASSWORD, 'email_confirm': True}, key=SECRET)
        assert status == 200, user
        return email, user['id']

    def login(self, email):
        status, session, _ = self.send('POST', '/auth/v1/token?grant_type=password', {'email': email, 'password': PASSWORD})
        assert status == 200, session
        return session

    def mail(self, to, count=1):
        """The latest mail to an address, once `count` have arrived."""
        for _ in range(100):
            found = self._mailpit('search?query=' + urllib.parse.quote(f'to:"{to}"'))['messages']
            if len(found) >= count:
                return self._mailpit('message/' + found[0]['ID'])
            time.sleep(.05)
        raise SystemExit(f'no mail for {to}')

    def _mailpit(self, path):
        return json.load(urllib.request.urlopen(f'{self.mail_url}/api/v1/{path}'))


def address(name):
    return f'{name}-{uuid.uuid4().hex[:12]}@example.com'


def token_in(mail):
    """The hash in the link of a mail."""
    link = mail['HTML'].split('href="')[1].split('"')[0].replace('&amp;', '&')
    return urllib.parse.parse_qs(urllib.parse.urlparse(link).query)['token'][0]


def challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')


def claims(token):
    return json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '=='))


def totp(secret, at=None):
    key = base64.b32decode(secret + '=' * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack('>Q', int(at or time.time()) // 30), 'sha1').digest()
    start = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[start:start + 4])[0] & 0x7fffffff) % 10**6:06}"
