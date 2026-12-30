"""Controller-only access to Box and Groq through the verified Gate 1 gateway."""

import json
from urllib.parse import urlencode
from uuid import uuid4

from gate1 import connectors
from gate2.fixtures import digest, encode

MODEL = "openai/gpt-oss-20b"
ADAPTER_SYSTEM_MESSAGE = """You repair a Python app by writing one small adapter. The adapter must make the app accept new_reply and keep accepting old_reply, without changing the original reader.
Return exactly one JSON object of the form {"code": "..."} with the Python source in "code". No Markdown.
A strict checker reads the code before it runs. The code must have exactly two top-level statements:
1. from .reader import read_rate as original_read_rate
2. def read_rate(payload): with no annotations and no decorators
Inside the function use only assignments to plain local names, if, return, comparisons, and/or/not, dict literals and constants. The only calls allowed are dict, type, isinstance, str, original_read_rate, and .get on a local name. The only subscript key allowed is "reference". At most 15 lines.
Local names must not start with an underscore. To copy the payload, use dict(payload), because .copy() is not allowed. Never use raise, try, import, loops, comprehensions, f-strings, regular expressions or any other call. Do not write your own validation. original_read_rate already rejects bad values, so pass every value you do not convert to it unchanged.
Compare old_reply with new_reply to find the field whose type changed. Copy the payload, convert only that field and only when it has the new type, then return original_read_rate(copy). True and False are not numbers here and must reach original_read_rate unchanged.
RENAMED_FIELDS
If earlier_attempts is present, those programs failed for the reason given. Fix that reason and do not repeat them."""


def adapter_message(moved=None):
    """The same rules every time. A renamed field adds one instruction and one more key the adapter may write."""
    if not moved:
        return ADAPTER_SYSTEM_MESSAGE.replace("RENAMED_FIELDS\n", "")
    keys = " and ".join(f'"{key}"' for key in dict.fromkeys(("reference", *moved)))
    renamed = "\n".join(f'The field "{field}" now arrives as "{name}". When "{field}" is missing and "{name}" is present, '
                        f'set "{field}" on the copy from .get("{name}"). Never write a fixed value.' for field, name in moved.items())
    return (ADAPTER_SYSTEM_MESSAGE.replace("RENAMED_FIELDS", renamed)
            .replace('The only subscript key allowed is "reference".', f"The only subscript keys allowed are {keys}."))


class Box:
    def __init__(self, folder="0"):
        if not folder.isdecimal():
            raise ValueError("invalid Box folder ID")
        self.folder = folder
        self.base = connectors.gateway("box")

    def download(self, file_id):
        if not isinstance(file_id, str) or not file_id.isdecimal():
            raise ValueError("invalid Box file ID")
        return connectors.send(self.base + f"/2.0/files/{file_id}/content", box_download=True)

    def upload(self, name, blob):
        boundary = uuid4().hex
        attributes = encode({"name": name, "parent": {"id": self.folder}})
        content = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"attributes\"\r\n\r\n".encode()
                   + attributes + f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                   f"filename=\"{name}\"\r\nContent-Type: application/json\r\n\r\n".encode()
                   + blob + f"\r\n--{boundary}--\r\n".encode())
        try:
            result = json.loads(connectors.send(self.base + "/upload/files/content", data=content,
                                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}))
        except connectors.ConnectorError as exc:
            if str(exc) != "connector_http_409":
                raise
            return self.find_identical(name, blob)
        entry, = result["entries"]
        return entry["id"]

    def find(self, name, *, pages=5):
        """Look for one file by name. Stop after a few pages, because the folder may hold the owner's other files."""
        query = {"usemarker": "true", "limit": 1000, "fields": "id,name,type"}
        for _ in range(pages):
            page = json.loads(connectors.send(self.base + f"/2.0/folders/{self.folder}/items?" + urlencode(query)))
            for entry in page["entries"]:
                if entry.get("type") == "file" and entry.get("name") == name:
                    return entry["id"]
            if not page.get("next_marker") or query.get("marker") == page["next_marker"]:
                return None
            query["marker"] = page["next_marker"]

    def find_identical(self, name, blob):
        query = {"usemarker": "true", "limit": 100, "fields": "id,name,type"}
        while True:
            page = json.loads(connectors.send(self.base + f"/2.0/folders/{self.folder}/items?" + urlencode(query)))
            for entry in page["entries"]:
                if entry.get("type") == "file" and entry.get("name") == name:
                    if digest(self.download(entry["id"])) == digest(blob):
                        return entry["id"]
                    raise ValueError("Box contains a different file at the case path")
            if not page.get("next_marker") or query.get("marker") == page["next_marker"]:
                raise ValueError("Box file could not be verified after conflict")
            query["marker"] = page["next_marker"]


LOOK_AHEAD_MESSAGE = """You help an agent look for trouble before it happens. An app reads a reply from an outside service. The app works today.
You get the app's reader, today's reply, and a list of ways the service could change its reply later.
Choose the two changes that are most likely to happen in real life and break this reader.
Return exactly one JSON object of the form {"replies": ["id", "id"]} using only ids from the list. No Markdown."""


class Groq:
    def choose(self, complaint):
        return connectors.choose_test("groq", MODEL, complaint)["test"]

    def ask(self, system, evidence, tokens):
        _, base = connectors.groq_connector()
        payload = {"model": MODEL, "max_completion_tokens": tokens, "reasoning_effort": "low", "include_reasoning": False,
                   "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": encode(evidence).decode()}]}
        document = json.loads(connectors.send(base + "/chat/completions", data=encode(payload),
                                              headers={"Content-Type": "application/json"}))
        return json.loads(document["choices"][0]["message"]["content"])

    def look_ahead(self, original, reply, options):
        value = self.ask(LOOK_AHEAD_MESSAGE, {"reader": original, "reply": reply, "changes": options}, 1024)
        return value["replies"]

    def propose(self, original, old, new, failure, earlier_attempts, moved=None):
        evidence = {"original_reader": original, "old_reply": old, "new_reply": new, "failure_signature": failure}
        if earlier_attempts:
            evidence["earlier_attempts"] = earlier_attempts
        value = self.ask(adapter_message(moved), evidence, 2048)
        if isinstance(value, dict) and set(value) == {"code"} and isinstance(value["code"], str):
            return value["code"]
