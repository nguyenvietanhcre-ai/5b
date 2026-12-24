"""Keep a failing gate's traceback in GitHub check annotations, preserving its exit code."""
import collections
import subprocess
import sys


def main():
    command = sys.argv[1:]
    if not command:
        raise SystemExit('Usage: python scripts/run_ci_gate.py COMMAND [ARG ...]')
    tail = collections.deque(maxlen=60)
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding='utf-8', errors='replace', bufsize=1)
    for line in process.stdout:
        print(line, end='', flush=True)
        tail.append(line)
    code = process.wait()
    if code:
        message = ''.join(tail)[-10000:]
        message = message.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
        print('::error title=CI gate failure::' + message, flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
