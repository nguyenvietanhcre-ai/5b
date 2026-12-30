# Game room storage, protocol version 1

Room state is owned by one `GameRoom` Durable Object for each
`tenant:game:room_id`. Boss uses its global event ID, with all grades sharing
one event and HP pool. `RoomDirectory` uses independent bounded buckets for
waiting rooms and invitation lookup. Neither object contains account or wallet
tables. The Game Worker has no public mutation or SQL administration endpoint.

`SchoolBackend` continues to own identity, session and profile authorization,
cross-game claims, quotas, discipline, rewards and owned result history. Every
HTTP game action validates the live account before remote work and rechecks it
before returning a result. WebSocket admission and verification use the same
authority. Socket verification is periodic; logout does not promise immediate
socket closure, while protected HTTP reads reject the invalid session.

## Commit and recovery boundaries

Admission reserves a generation and durable Main control message, sends it to
the room, then activates the claim after acknowledgment. A transport timeout
does not prove rejection or refund a live claim. The bounded Main scheduler
retries controls without a client request. Accepted room commands atomically
commit state, idempotency receipt and terminal outbox before network calls.

Main applies each terminal event once in its account transaction, using the
existing reward and quota rules, then returns a compact receipt. Room-to-Main
delivery can repeat; ledger effects cannot. A pending result displays no
unconfirmed XP. Boss sends bounded, ordered final pages and waits for earlier
same-day event settlement before applying the original first-event policy.

Questions are immutable pinned snapshots, shared within an isolate through a
16 MiB cache. The room alarm chooses the next game deadline, control/settlement
retry, directory delivery or retention deadline. WebSockets use Hibernation;
durable state and private attachments restore the connection after eviction.

After 30 days from the first valid Main final acknowledgment, the room may
discard temporary question/command payloads only if owned history is ready and
the terminal directory update was acknowledged. Pending events are retained.
An authorization fence and compact tombstone remain; final owner reads use
Main history after compaction.

## Configuration

Cloud uses a separate `5bmath-game-rooms` Worker, two new SQLite classes
(`GameRoom`, `RoomDirectory`), and a private `AUTHORITY` service binding to the
existing account Worker. Main adds `GAME_SERVICE`, `ROOM_ROUTING_V1=1`, and a
comma-separated `ROOM_NEW_GAMES_V1` cohort from `duel,capture_flag,duel_bot,boss`.
The existing SchoolBackend namespace, tenant and Pages backend remain intact.
Never deploy the example file with a guessed tenant or account namespace.

Native uses the same state machine with one small SQLite file per room in a
durable directory. Set `MAM_TOAN_ROOM_ROUTING_V1=1`,
`MAM_TOAN_ROOM_DIRECTORY` to a protected data-volume location, and
`MAM_TOAN_ROOM_NEW_GAMES_V1` to the accepted game cohort. Room databases are
live application data after activation, not disposable test fixtures.

## Rollout and rollback

1. Test with generated fixtures, including real Workerd RPC, alarms,
   Hibernation, auth revocation, lost responses, replay and ledger rollback.
2. Preserve current data, WAL, configuration and source hashes; inspect active
   legacy rooms. Apply additive migration 0112 with new admission disabled.
3. Existing rooms keep their recorded owner. Enable new-room cohorts only
   after Native acceptance and a Cloud canary; never hot-copy or dual-write a
   room. Legacy readers remain available until their rooms drain.
4. On error, disable **new creation** by emptying the game-cohort flag. Keep
   routing, namespaces, current data and compatible room code alive to drain
   admitted rooms and settlement outboxes. Do not revert to a binary that
   cannot recognize `room-v1` claims or restore an old database over new ledger
   entries. Room recovery requires a compatible forward fix.

## Measurement

Report the physical sum of School, GameRoom and Directory SQL counters,
including mandatory account authorization. Separate warm/cold reads, commands,
idle alarms and concurrent study/game traffic. Record raw per-request latency,
source hashes, flags, errors and RPC counts. A lower Main counter alone is not
evidence of a lower total cost. A service hop adds invocations even if frontend
request counts stay unchanged. Local Workerd timings are not production p95.
