"""Keep a failing gate's traceback in GitHub check annotations, preserving its exit code."""
import collections
import re
import subprocess
import sys


def main():
    command = sys.argv[1:]
    if not command:
        raise SystemExit('Usage: python scripts/run_ci_gate.py COMMAND [ARG ...]')
    tail = collections.deque(maxlen=500)
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding='utf-8', errors='replace', bufsize=1)
    for line in process.stdout:
        print(line, end='', flush=True)
        tail.append(line)
    code = process.wait()
    if code:
        output = ''.join(tail)
        blocks = re.split(r'(?m)(?=^(?:ERROR|FAIL): )', output)
        failures = [block for block in blocks if block.startswith(('ERROR: ', 'FAIL: '))]
        for block in failures[-20:] or [output]:
            # Check annotations truncate large messages. Put the root exception
            # in a bounded message rather than losing it behind test progress.
            title = block.splitlines()[0][:150] if failures else 'CI gate failure'
            message = block.encode('utf-8')[-2400:].decode('utf-8', errors='replace')
            escape = lambda text: text.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
            print('::error title=' + escape(title) + '::' + escape(message), flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
