// Synchronous, scalar-only observation: never advances or retains the cursor.
export function snapshot(cursor) {
  const read = cursor.rowsRead, written = cursor.rowsWritten;
  if (!Number.isSafeInteger(read) || read < 0 ||
      !Number.isSafeInteger(written) || written < 0) {
    throw new TypeError('Invalid SQL cursor statistics');
  }
  return [read, written];
}
