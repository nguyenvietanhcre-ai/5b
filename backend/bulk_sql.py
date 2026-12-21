"""Small parameter-bound batches, within the DO SQLite 100-bind limit."""
BIND_LIMIT = 96


def chunks(rows, size):
    for offset in range(0, len(rows), size):
        yield rows[offset:offset + size]


def insert_rows(db, statement, rows, *, require_all=False):
    if not rows:
        return
    width = len(rows[0])
    for group in chunks(rows, BIND_LIMIT // width):
        sql = statement + ' VALUES ' + ','.join('(' + ','.join('?' for _ in range(width)) + ')' for _ in group)
        cursor = db.execute(sql, [value for row in group for value in row])
        if require_all and cursor.rowcount != len(group):
            raise ValueError('Reward ledger changed during settlement; retry the transaction')
