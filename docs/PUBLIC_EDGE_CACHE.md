# Public routes and Edge Cache

The gateway caches reviewed, anonymous public documents and `GET /api/website/legal`.
It does not cache family/session/bootstrap, wallet, entitlements, attempts, AI,
school options or other authenticated APIs. Game capabilities already avoids
SQLite and retains its direct path.

Public responses use `Cache-Control: public, max-age=0, s-maxage=3600,
stale-while-revalidate=86400`. Requests with cookies, authorization, family/CSRF
context, ranges or unreviewed query inputs bypass content caching. Only reviewed
200 responses of the expected type without Set-Cookie are stored.

The internal cache key contains the host, a hash of the public build and gateway,
and the tenant Durable Object's current epoch. Before serving any cached content,
the gateway checks the epoch and maintenance gate. A cold DO owner runs the full
release/maintenance check; subsequent control probes read memory without SQL or
durable-storage operations. Successful administrative mutations rotate the epoch
after commit and before returning their response. Unauthorized/failed mutations
do not invalidate it. A new owner also gets a new epoch. This makes old entries
unreachable across data centers, without requiring a local-only cache.delete().

Admin updates through `/api/staff/*` and `/api/website/admin/*` invalidate
automatically, as do successful operational writes. For an out-of-band update,
use `POST /api/staff/public-cache/invalidate` with the normal admin session,
same-origin request, CSRF token and empty JSON object. Do not expose an operator
token to browsers. Static public HTML changes use a new build hash on deployment;
private learning responses remain live and uncached.

The [Cache API](https://developers.cloudflare.com/workers/runtime-apis/cache/)
does not implement stale-while-revalidate. The gateway retains an internal copy
for at most 90,000 seconds, serves it fresh for 3,600 seconds, and explicitly
revalidates within the next 86,400 seconds with waitUntil. An in-flight map limits
duplicate fills within one isolate. The maintenance/version check precedes both
fresh and stale content. Cache failures do not replace origin data with an empty
200 response. Diagnostic CF-Cache-Status and X-5BMath-Cache come from actual
cache lookup/fill results, not a browser/bot user-agent heuristic.

## Routes

`/dang-ky-kiem-tra-dau-vao/` is an existing public, rendered form with its own
canonical URL and sitemap entry. Its no-slash and index.html aliases redirect
to the canonical path, preserving the query string. Baseline verification on
25 December 2026 already returned 200 on localhost and production; the reported
historical 404 was not reproducible. Regression checks retain the correct route.
`/bai-tap-toan-lop-5/`, which did return 404, redirects permanently to the existing
`/bai-hoc-toan-lop-5/` catalogue. Redirects and uncached static documents also use
the SQL-free warm control gate; unknown paths retain a real 404.

## Validation and limits

The real local Python Workerd/SQLite and Cache API regression uses synthetic data
and two independent gateway caches. For 40 requests per arm (20 documents plus
20 public API reads), the previous uncached path read 60 SQL rows; the warm path
read zero HTTP SQL rows and made zero origin content calls. It also checks both
caches after admin invalidation, blocking during maintenance, 401/403 rejection,
credential bypass and uncached/redirect gates. Unit tests cover expiry, SWR,
restart, concurrent fills and private/error responses.

This is a controlled benchmark, not a production daily quota measurement.
Cold fills, valid admin changes and expiry still read the origin. The gate still
performs an internal RPC; this change does not make Worker/DO invocations zero.
Native HTTP serves the cache policy and canonical routes; actual Cloudflare cache
HIT behavior is verified on the local gateway runtime and production gateway.

## Deployment and rollback

Keep the existing tenant, namespace, flags, secrets, SQL migrations and learner
data. Deploy the backward-compatible backend control endpoint before the new
Pages gateway. Verify real routes, MISS/HIT, private bypass and maintenance in
isolated tests. Localhost updates retain its current data volume and LAN bindings.

Rollback Pages to the previous gateway first, then roll back backend code using
the same current data namespace. Native rollback uses the retained previous
container/image and current volume. Do not restore an old database, reset users,
regrade AI results or change namespace/bindings to roll back this cache feature.
