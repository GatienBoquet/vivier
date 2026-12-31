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

The [demo project](demo/supabase) on Linux with 2 cores, shared with the program that sends the requests. Medians:

| | Supabase | Vivier | |
|---|---:|---:|---:|
| New project, from the reserve | 3,927 ms | 2.1 ms | 1899x |
| New project, cloned on demand | 3,927 ms | 140 ms | 28x |
| New project, first account, sign-in and read | 5,044 ms | 162 ms | 31x |
| Memory per project | 214 MiB | 52 MiB | 4.1x |
| Rows under row-level security, one at a time | 2.03 ms | 0.41 ms | 4.9x |
| Embedded table, one at a time | 2.04 ms | 0.62 ms | 3.3x |
| Function call, one at a time | 1.72 ms | 0.82 ms | 2.1x |
| Current user, one at a time | 2.81 ms | 0.51 ms | 5.5x |
| Password sign-in, one at a time | 74.50 ms | 59.82 ms | 1.2x |
| Rows under row-level security, 16 connections | 742/s | 5,876/s | 7.9x |
| Embedded table, 16 connections | 713/s | 4,087/s | 5.7x |
| Function call, 16 connections | 759/s | 2,774/s | 3.7x |
| Current user, 16 connections | 448/s | 4,286/s | 9.6x |
| Password sign-in, 16 connections | 25/s | 33/s | 1.3x |

On a 12-core laptop under WSL2, with an earlier version and a one-table project, starting took 5.0 s with Supabase, 0.23 s
on demand and 1.6 ms from the reserve.

Two remarks:

- The first line is large because the work was done in advance. What an agent feels is the third line.
- Passwords gain little: hashing one is slow on purpose, in both.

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

    blood build -o vivier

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
| REST (PostgREST) | Reads and writes on `public` under row-level security, upserts, counts, `.single()`, functions, JSON paths, `and`/`or`, related tables one level deep. Filters: `eq neq gt gte lt lte like ilike is in`, and `not` |
| Auth (GoTrue) | Sign-up with or without confirmation, passwords, refresh tokens, PKCE, links and codes by e-mail, address changes, invitations, authenticator apps, administrator routes |
| Storage | Upload, replace, download, list and remove, under row-level security, with size and type limits |

Mails go to the Mailpit of the Supabase CLI, with your own templates. All projects share it.

## What is not rewritten

Anything missing answers `501` and says so, rather than guessing.

- **Realtime**, **Edge Functions**, **Studio**, analytics and image transformations. Nothing exists for these.
- **REST:** schemas other than `public`, related tables more than one level deep, full-text search, and the `match`,
  `imatch`, `cs`, `cd`, `ov`, range and `isdistinct` filters.
- **Auth:** OAuth providers, SSO, anonymous users, phone numbers, passkeys, hooks.
- **Storage:** signed URLs, copy, move, resumable uploads, S3.
- **Postgres itself**, of course: it is Supabase's own build, and it also hashes the passwords.

Also good to know:

- Tokens are signed with the local shared secret (HS256), so they are not valid on a real service.
- Blood's cryptography is not audited. The API only listens on 127.0.0.1.
- Clones share the password and the vault key of the template.
- Eight requests run at once per project. Eight simultaneous password sign-ins make the others wait.
- Foreign keys are remembered for a second: just after one is renamed, a related table may fail to load.
- Files already in the template's Storage are not copied, only their rows.
- Stopping `serve` leaves the projects it handed out running.
- Making a template relies on the experimental native runtime of the Supabase CLI, tested with 3.8.0.

## How it works

    agent ── get ──> vivier serve ── cp --reflink ──> projects/14000/   Postgres on 14000, API on 14001
                                                      projects/14002/   Postgres on 14002, API on 14003

- A template is a cleanly stopped data directory, the command that ran it, and the Auth settings of the project.
- Each request to the API is one round trip and one transaction, in which Postgres takes the caller's role. Row-level
  security, constraints and JSON output are therefore Postgres's own.
- Links, codes and challenges are claimed inside that transaction, so that two simultaneous requests cannot both use one.

| Path | Content |
|---|---|
| `src/pond.blood` | Cloning, starting and stopping projects; the reserve |
| `src/api/` | REST, Auth and Storage |
| `tools/make_template.py` | Turns a running Supabase project into a template |
| `tests/` | Comparison with the real Supabase, collisions, reserve, official client |
| `bench/` | The measurements above |

## Tests

    blood test          # unit tests
    demo/run.sh         # everything else, against the real Supabase

`tests/compare.py` asks both APIs the same 153 questions. 141 answers are identical; the 12 others are listed in the
script with the reason, and any other difference fails the test.

[MIT](LICENSE). Vivier is not affiliated with Supabase.
