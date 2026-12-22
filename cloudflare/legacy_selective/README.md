# Legacy SQL delta

This package contains the reviewed nine changed modules and thirteen added
code/migration files for the existing legacy service. Apply it to the exact
716-module F16 baseline with `python cloudflare/legacy_selective/build.py
--source <retained-baseline> --output <new-directory>`. Hashes must reproduce
the reviewed729-module tree;707 protected modules remain byte-identical.

Release in order: fresh baseline/quota/ownership and recovery bookmark; close
the fixed tenant release; complete the bounded typed-row/full-source-BLOB
baseline; migrate; audit; backfill four game rooms per call and independently
verify Python/SQL facts; audit again; activate/open; postflight; remove the
temporary release binding. Keep TRANSFER_ENABLED=false and all existing rights.
Code rollback uses the CURRENT database and preserves all new business writes.

The original private source assets, SDK, learner data, backups, test state and
local receipts are retained outside Git. CI exercises portable synthetic
contracts; isolated actualWorkerd/source/role/race/rollback/performance and live
preservation gates are additional release requirements. No main merge.
