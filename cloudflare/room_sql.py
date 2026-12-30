"""Minimal DO SQL adapter; never initializes the SchoolBackend database."""
from sqlite_storage import Cursor, bind_parameters


class RoomSQL:
    def __init__(self, storage):
        self.storage = storage

    def execute(self, statement, parameters=()):
        statement, values = bind_parameters(statement, parameters)
        # Every Room query is fully consumed. Reuse the existing bounded
        # complete-result bridge to cross the Python/JS boundary once for small
        # results, retaining the same physical cursor for large results. None
        # only means unavailable before SQL; dispatched failures are not retried.
        materialize = getattr(self.storage.sql, 'materialize', None)
        complete = materialize(statement, *values) if callable(materialize) else None
        if complete is None:
            cursor = self.storage.sql.exec(statement, *values)
            return Cursor(list(cursor.columnNames), list(cursor.raw()))
        names, rows = complete
        return Cursor(names, rows)

    def transaction(self, callback):
        outcome = {}
        def run():
            try:
                outcome['result'] = callback()
            except BaseException as error:
                outcome['error'] = error
                raise RuntimeError('Room transaction aborted')
        try:
            self.storage.transactionSync(run)
        except Exception:
            if 'error' in outcome:
                raise outcome['error']
            raise
        return outcome.get('result')
