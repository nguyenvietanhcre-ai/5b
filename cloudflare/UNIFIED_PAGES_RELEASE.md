# Unified Pages release

Build and deploy from this checkout, with its own `wrangler.toml`. The production
BACKEND is `5bmath-api-release-20261129`. Production has no legacy demo D1 binding;
removing a binding does not delete its database. Preview bindings remain separate.

Run `python scripts/check_pages_backend.py --self-test` before upload, then
`node scripts/build-pages.cjs work/pages-release cloudflare-live` and the Pages SEO
check for that output. Deploy that output with the existing approved Cloudflare
profile and the project's production branch label. A Pages branch label is not a
Git merge or push.

Do not allow Wrangler to discover an ancestor checkout's old configuration:
the retired `5bmath-api` has a different data namespace and is locked. After
upload, verify the actual deployment's BACKEND and absence of production D1,
not only the project settings before upload. Preserve the current B namespace,
provider secrets, learner data, and all writes made after cutover.

Application release `13a1e44` is shared by Native and the Worker. This follow-up
changes deployment configuration, its CI guard and documentation only; the
sealed backend/frontend and active Worker module bytes stay unchanged.
