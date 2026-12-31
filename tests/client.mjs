// Uses the official client the way an application does: API_URL, PUBLISHABLE_KEY and SECRET_KEY in the environment.
import assert from 'node:assert/strict'
import { createClient } from '@supabase/supabase-js'

const { API_URL, PUBLISHABLE_KEY, SECRET_KEY } = process.env
const visitor = createClient(API_URL, PUBLISHABLE_KEY)
const admin = createClient(API_URL, SECRET_KEY)
const email = `client-${Date.now()}@example.com`
const password = 'Correct-horse-9'
const ok = ({ data, error }) => { assert.equal(error, null); return data }

const steps = {
  'a page of another site may call the API': async () => {
    const asked = { origin: 'http://localhost:3000', 'access-control-request-method': 'POST', 'access-control-request-headers': 'apikey,authorization,content-type' }
    const { headers } = await fetch(`${API_URL}/auth/v1/token?grant_type=password`, { method: 'OPTIONS', headers: asked })
    assert.match(headers.get('access-control-allow-headers'), /authorization/)
    assert.equal((await fetch(`${API_URL}/auth/v1/health`, { headers: { origin: asked.origin } })).headers.get('access-control-allow-origin'), '*')
  },
  'visitors read what is public': async () => assert.equal(ok(await visitor.from('todos').select('id,title').eq('done', true).limit(2)).length, 2),
  'row-level security refuses a visitor': async () => assert.equal((await visitor.from('todos').insert({ title: 'no' })).error.code, '42501'),
  'an administrator creates an account': async () => ok(await admin.auth.admin.createUser({ email, password, email_confirm: true })),
  'a wrong password is refused': async () => assert.equal((await visitor.auth.signInWithPassword({ email, password: 'nope' })).error.code, 'invalid_credentials'),
  'sign in': async () => ok(await visitor.auth.signInWithPassword({ email, password })),
  'insert and read back': async () => assert.equal(ok(await visitor.from('todos').insert({ title: 'mine', list_id: 1 }).select('title,lists(name)').single()).lists.name, 'list 1'),
  'only own rows are visible': async () => assert.equal((await visitor.from('todos').select('*', { count: 'exact', head: true })).count, 1),
  'update': async () => assert.equal(ok(await visitor.from('todos').update({ done: true }).eq('title', 'mine').select())[0].done, true),
  'call a function': async () => assert.equal(ok(await visitor.rpc('add', { a: 2 })), 3),
  'upload, read and remove a file': async () => {
    const path = `${ok(await visitor.auth.getUser()).user.id}/note.txt`
    ok(await visitor.storage.from('papers').upload(path, new Blob(['hello'], { type: 'text/plain' })))
    assert.equal(await ok(await visitor.storage.from('papers').download(path)).text(), 'hello')
    assert.equal(ok(await visitor.storage.from('papers').remove([path])).length, 1)
  },
  'refresh the session': async () => assert.ok(ok(await visitor.auth.refreshSession()).session),
  'change metadata': async () => assert.equal(ok(await visitor.auth.updateUser({ data: { name: 'G' } })).user.user_metadata.name, 'G'),
  'delete': async () => assert.equal((await visitor.from('todos').delete().eq('title', 'mine')).error, null),
  'sign out': async () => assert.equal((await visitor.auth.signOut()).error, null),
}
for (const [name, step] of Object.entries(steps)) { await step(); console.log('ok    ', name) }
process.exit(0)
