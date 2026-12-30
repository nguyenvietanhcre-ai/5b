"""Minimal DO SQL adapter; never initializes the SchoolBackend database."""
from sqlite_storage import Cursor, bind_parameters


class RoomSQL:
    def __init__(self, storage):
        self.storage = storage

    def execute(self, statement, parameters=()):
        statement, values = bind_parameters(statement, parameters)
        cursor = self.storage.sql.exec(statement, *values)
        return Cursor(list(cursor.columnNames), list(cursor.raw()))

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
