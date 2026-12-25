#!/bin/bash
set -euo pipefail
umask 077
[[ "${CONFIRM_OFFLINE:-}" == yes ]]
file="${1:?Specify trusted backup archive}"
stage="${2:?Specify a new empty staging directory on trusted storage}"
expected=$(awk 'NR==1 {print $1}' "$file.sha256")
[[ "$expected" =~ ^[a-fA-F0-9]{64}$ ]]
actual=$(sha256sum -- "$file")
[[ "${actual%% *}" == "$expected" ]] || { echo "Archive checksum mismatch" >&2; exit 1; }
# Restore to staging, never directly over live databases. Archive paths are
# relative to /, so staging contains the original directory hierarchy.
mkdir -- "$stage"
python3 - "$file" "$stage" <<'PY'
import sys, tarfile
from pathlib import PurePosixPath
with tarfile.open(sys.argv[1], "r:gz") as archive:
    for member in archive.getmembers():
        path = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts or not (member.isfile() or member.isdir()):
            raise ValueError(f"Unsafe or unsupported archive member: {member.name}")
    archive.extractall(sys.argv[2], filter="data")
PY
echo "Archive extracted to staging. Verify database integrity and migrate explicitly to compatible storage before startup."
