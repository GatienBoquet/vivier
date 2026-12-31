# Vivier

**A ready-to-use local Supabase project for each coding agent, in about 2 ms.**

`supabase start` takes several seconds, and a full project per agent takes a few hundred megabytes. Vivier keeps cloned
projects running in reserve and hands one out per request. Each one is a real Supabase Postgres, with your schema, your
policies and your seed data. In front of it, a single small program written in [Blood](https://github.com/anomalyco/blood)
replaces the REST, Auth and Storage services.

It began as a question: how much of the local Supabase can be rewritten in Blood, and is it worth it? It works with any
Supabase project, within the limits [listed below](#what-is-not-rewritten).

> A prototype, for local development on Linux or WSL2 (x86-64). Never expose it to a network.

## Results

The [demo project](demo/supabase) on an 8-core Debian server, which also runs the program that sends the requests:

| | Supabase | Vivier | |
|---|---:|---:|---:|
| New project, from the reserve | 4,394 ms | 1.4 ms | 3189x |
| New project, cloned on demand | 4,394 ms | 204 ms | 21x |
| New project, first account, sign-in and read | 5,446 ms | 125 ms | 44x |
| Memory per project | 218 MiB | 54 MiB | 4.1x |
| Rows under row-level security, one at a time | 1.96 ms | 0.52 ms | 3.8x |
| Embedded table, one at a time | 2.25 ms | 0.65 ms | 3.4x |
| Function call, one at a time | 1.97 ms | 0.92 ms | 2.2x |
| Current user, one at a time | 2.43 ms | 0.58 ms | 4.2x |
| Password sign-in, one at a time | 57.64 ms | 44.41 ms | 1.3x |
| Rows under row-level security, 16 connections | 1,211/s | 13,420/s | 11x |
| Embedded table, 16 connections | 1,146/s | 12,017/s | 10x |
| Function call, 16 connections | 1,214/s | 9,345/s | 7.7x |
| Current user, 16 connections | 752/s | 11,505/s | 15x |
| Password sign-in, 16 connections | 34/s | 164/s | 4.8x |

With only 2 cores, the third line is 31x and the gains with 16 connections go from 1.3x to 9.6x. These numbers are those
of version 0.1. On 2 cores, side by side, version 0.2 reads rows at the same speed and calls functions about twice as fast.

Two remarks:

- The first line is large because the work was done in advance. What an agent feels is the third line.
- One password sign-in gains little: hashing is slow on purpose, in both. Vivier hashes several at once, on all cores.

## How close is it to Supabase?

Supabase tests its JavaScript client against a real server. The same tests, unchanged, against Vivier:

| Tests of | Passed | What fails |
|---|---:|---|
| Database (`postgrest-js`) | 262 of 272, 96 % | Only the text next to two status codes, which Blood's web library leaves empty |
| Storage (`storage-js`) | 60 of 65, 92 % | Resizing images |
| Auth (`auth-js`) | 94 of 120, 78 % | Passkeys and security keys, acting as an OAuth server, sign-in with Google, RSA signing keys |

Only the tests that need a server and that pass on the real Supabase count. For Auth, the keys of the tests are signed with
the shared secret of local projects instead of RSA. Run them yourself:

    blood build -o vivier
    tests/official.py ./vivier ~/vivier-tests

## What it makes possible

- **One database per agent.** Agents that work in parallel stop breaking each other's data and migrations.
- **A clean database per test run or per branch**, thrown away afterwards.
- **Many projects on one laptop**, because each costs tens of megabytes instead of hundreds.
- **Trying a risky migration** on a copy of your seeded project, in a fraction of a second.

## Try it

    demo/run.sh

This needs Node, npm, Python 3 and `blood` 0.0.28. It runs the [demo project](demo/supabase) on the real Supabase and on
Vivier, compares their answers, tries to use one-time actions twice, measures both, and writes `demo/results.md`. It takes
a few minutes, and downloads about 500 MB the first time.

## Use it with your project

Download `vivier-linux-x86_64` from the [releases](https://github.com/GatienBoquet/vivier/releases), or build it with
`blood build -o vivier`. Then:

    # In your project: start the real Supabase once, and turn it into a template. This stops it.
    export SUPABASE_EXPERIMENTAL_STACK_ENABLED=1
    supabase start --runtime native
    path/to/vivier/tools/make_template.py "$(command -v supabase)" . ~/vivier/template

    mkdir -p ~/vivier/projects
    ./vivier serve ~/vivier/template ~/vivier/projects /tmp/vivier.sock &

    ./vivier get /tmp/vivier.sock          # API_URL, DB_URL and the keys of a ready project
    ./vivier rm /tmp/vivier.sock 14000     # stops and deletes it, by the port in its DB_URL

Run it as a normal user, because Postgres refuses root. Make the template again when your migrations change.
`supabase-js` needs no change: give it the `API_URL` and the key.

## What is rewritten

| Service | Covered |
|---|---|
| REST (PostgREST) | Reads and writes under row-level security in every schema of the project; all filters, including full-text search and ranges; related tables at any depth, through join tables, views and functions; spreads and aggregates; functions with several versions; upserts, defaults, counts, limits on the rows changed, CSV, GeoJSON and query plans |
| Auth (GoTrue) | Sign-up with or without confirmation, passwords, refresh tokens, PKCE, links and codes by e-mail, address changes, invitations, accounts without an address, authenticator apps, administrator routes |
| Storage | Buckets; upload, replace, download (whole or in part), copy, move, list and remove files; signed links to read and to upload; all under row-level security, with size and type limits |

Mails go to the Mailpit of the Supabase CLI, with your own templates. All projects share it.

## What is not rewritten

Anything missing answers `501` and says so, rather than guessing.

- **Realtime**, **Edge Functions**, **Studio**, analytics and image transformations. Nothing exists for these.
- **REST:** `PUT`, the `Range` header, media types of your own, and headers set by a function.
- **Auth:** OAuth providers, SSO, linked identities, phone numbers, passkeys and security keys, hooks, and the OAuth server.
- **Storage:** resumable uploads, S3, and keeping old versions of files.
- **Postgres itself**, of course: it is Supabase's own build, and it also hashes the passwords.

Also good to know:

- Tokens are signed with the local shared secret (HS256), so they are not valid on a real service.
- Blood's cryptography is not audited. The API only listens on 127.0.0.1.
- Clones share the password and the vault key of the template.
- Eight requests run at once per project. Eight simultaneous password sign-ins make the others wait.
- Foreign keys and functions are remembered for a second: just after one is renamed, a request may fail.
- A full-text search with a language uses the database's own language for the column.
- Files already in the template's Storage are not copied, only their rows.
- Stopping `serve` leaves the projects it handed out running.
- Making a template relies on the experimental native runtime of the Supabase CLI, tested with 3.8.0.

## How it works

    agent ── get ──> vivier serve ── cp --reflink ──> projects/14000/   Postgres on 14000, API on 14001
                                                      projects/14002/   Postgres on 14002, API on 14003

- A template is a cleanly stopped data directory, the command that ran it, and the settings of its REST and Auth services.
- Each request to the API is one round trip and one transaction, in which Postgres takes the caller's role. Row-level
  security, constraints and JSON output are therefore Postgres's own.
- Links, codes and challenges are claimed inside that transaction, so that two simultaneous requests cannot both use one.

| Path | Content |
|---|---|
| `src/pond.blood` | Cloning, starting and stopping projects; the reserve |
| `src/api/` | REST, Auth and Storage |
| `tools/make_template.py` | Turns a running Supabase project into a template |
| `tests/` | Comparison with the real Supabase, official tests, collisions, reserve, official client |
| `bench/` | The measurements above |

## Tests

    blood test          # unit tests
    demo/run.sh         # everything else, against the real Supabase
    tests/official.py   # Supabase's own tests

`tests/compare.py` asks both APIs the same 266 questions. 258 answers are identical; the 8 others are listed in the
script with the reason, and any other difference fails the test.

[MIT](LICENSE), with a part from [PostgREST](THIRD_PARTY.md). Vivier is not affiliated with Supabase.
