"""Pin local_client.py to the DNF.exe selected by the Docker instance."""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = Path(__file__).resolve().parent / "local_client.py"
PIN = re.compile(r'^SUPPORTED_EXE = "[0-9a-f]{64}"$', re.M)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    config_path = ROOT / "runtime" / "docker" / "instance.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    client_dir = config.get("client_dir")
    if not isinstance(client_dir, str) or not client_dir.strip():
        raise ValueError("instance.json has no client_dir")
    executable = Path(client_dir) / "DNF.exe"
    if not executable.is_file():
        raise ValueError("DNF.exe not found: %s" % executable)
    digest = sha256(executable)
    text = LAUNCHER.read_text(encoding="utf-8")
    match = PIN.search(text)
    if match is None:
        raise ValueError("SUPPORTED_EXE pin not found in %s" % LAUNCHER)
    current = match.group(0).split('"')[1]
    if current == digest:
        print("already %s" % digest)
        print(executable)
        return
    updated = PIN.sub('SUPPORTED_EXE = "%s"' % digest, text, count=1)
    temporary = LAUNCHER.with_suffix(".py.tmp")
    temporary.write_text(updated, encoding="utf-8", newline="\n")
    temporary.replace(LAUNCHER)
    print("updated %s" % digest)
    print("was %s" % current)
    print(executable)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(error, file=sys.stderr)
        sys.exit(1)
