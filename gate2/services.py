"""Controller-only access to Box and Groq through the verified Gate 1 gateway."""

import json
from urllib.parse import urlencode
from uuid import uuid4

from gate1 import connectors
from gate2.fixtures import digest, encode

MODEL = "openai/gpt-oss-20b"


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


class Groq:
    def choose(self, complaint):
        return connectors.choose_test("groq", MODEL, complaint)["test"]

    def propose(self, original, old, new, failure, feedback):
        _, base = connectors.groq_connector()
        system = (
            'Return exactly one JSON object of the form {"code": "..."} with the Python source in "code". '
            "No Markdown. At most 15 lines. "
            "Import from .reader import read_rate as original_read_rate and define read_rate(payload). "
            "Use only ordinary conditionals, dict, type, isinstance, str, int, bool, and dict.get. "
            "Preserve the reader's validation and delegate to original_read_rate. No other imports or capabilities."
        )
        evidence = {"original_reader": original, "old_reply": old, "new_reply": new, "failure_signature": failure}
        if feedback:
            evidence["failed_check"] = feedback
        payload = {"model": MODEL, "max_completion_tokens": 2048, "reasoning_effort": "low", "include_reasoning": False,
                   "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": encode(evidence).decode()}]}
        document = json.loads(connectors.send(base + "/chat/completions", data=encode(payload),
                                              headers={"Content-Type": "application/json"}))
        value = json.loads(document["choices"][0]["message"]["content"])
        return value["code"] if isinstance(value, dict) and set(value) == {"code"} else None
