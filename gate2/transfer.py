"""Install uploads as the default exec user, including the private child token."""

import re
from urllib.parse import urlencode
from uuid import uuid4

from gate1.sprites import GateError
from gate2.fixtures import digest
from gate2.lab import ROOT, TOKEN_PATH

STAGING = ROOT + "/.stage"
PRIVATE = ROOT + "/.private"
MAKE_DIRECTORIES = r'''
set -eu
for folder do
    mkdir -p -m 700 -- "$folder"
    test "$(stat -c %u -- "$folder")" = "$(id -u)"
    test -w "$folder"
    test -x "$folder"
done
'''
COPY = r'''
set -eu
umask 077
temp=$(mktemp -- "$2.XXXXXX")
trap 'rm -f -- "$temp"' EXIT
cat -- "$1" > "$temp"
mv -T -- "$temp" "$2"
'''
VERIFY = r'''
set -eu
test -f "$1"
test "$(stat -c %u -- "$1")" = "$(id -u)"
test -r "$1"
test -w "$1"
if [ "$2" = private ]; then
    test "$(stat -c %a -- "$1")" = 600
else
    actual=$(sha256sum -- "$1")
    test "${actual%% *}" = "$2"
fi
'''


def make_directories(api, name, folders):
    api.exec(name, ["sh", "-c", MAKE_DIRECTORIES, "prepare-directories", *folders])


def prepare_private(api, name):
    api.exec(name, ["sh", "-c",
        'set -eu; mkdir -m 700 -- "$1"; test "$(stat -c %u:%a -- "$1")" = "$(id -u):700"',
        "prepare-private", PRIVATE])


def give_exec_user_access(api, name, staged):
    uid = api.exec(name, ["id", "-u"]).strip().decode("ascii")
    if not re.fullmatch(r"[0-9]{1,10}", uid):
        raise GateError("could not identify the default exec user")
    # Only this fixed command needs privilege. HTTP uploads of mode 0600 are owned by root.
    events = api.request("POST", api.path(name) + "/exec", {
        "argv": ["chown", "--", uid, staged], "user": "root", "stream": False,
        "timeout_ms": 6000, "output_encoding": "base64", "max_output_bytes": 1024,
    }, timeout=8)
    final = next((event for event in reversed(events) if event.get("type") == "exec"), {})
    if final.get("exit_status") != 0:
        raise GateError("could not give the exec user access to the staged child token")


def install_file(api, name, target, blob, *, private=False):
    staged = f"{STAGING}/{uuid4().hex}"
    endpoint = api.path(name) + "/fs/write?" + urlencode({
        "path": staged, "mode": "0600" if private else "0644", "mkdirParents": "false",
    })
    try:
        api.request("PUT", endpoint, blob, timeout=30)
        if private:
            give_exec_user_access(api, name, staged)
        api.exec(name, ["sh", "-c", COPY, "copy-staged", staged, target])
    finally:
        try:
            api.exec(name, ["sh", "-c", 'rm -f -- "$1" && test ! -e "$1" && test ! -L "$1"',
                            "remove-staged", staged], timeout=8)
        except (GateError, OSError):
            raise GateError("could not verify deletion of the staged upload") from None
    api.exec(name, ["sh", "-c", VERIFY, "verify-file", target, "private" if private else digest(blob)])


def save_child(api, controller, meta, save, policy):
    minted = api.request("POST", "/tokens", policy)
    token_id, token = minted["id"], minted["token"]
    if not isinstance(token_id, str) or not token_id or not isinstance(token, str) or not token or token_id == token:
        raise GateError("Fly did not return a valid child credential")
    meta["child_id"] = token_id
    save()
    install_file(api, controller, TOKEN_PATH, token.encode(), private=True)
