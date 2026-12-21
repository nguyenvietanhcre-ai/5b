export function consume(sql, statement, parameters) {
  const c = sql.exec(statement, ...Array.from(parameters));
  const names = c.columnNames, initial = c.rowsRead;
  const rows = Array.from(c.raw());
  return JSON.stringify({names, rows, initial, read:c.rowsRead, written:c.rowsWritten});
}
