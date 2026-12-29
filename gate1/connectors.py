"""Runs only on the patient, using Fly's credentialed connector gateway."""

import base64
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

GROQ_API = "https://api.groq.com/openai/v1"
USER_AGENT = "ItWorkedYesterday-Gate1/1.0"
MODEL_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}"


class ConnectorError(RuntimeError):
    pass


class BoxRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, url):
        target = urlsplit(url)
        domain = target.hostname or ""
        allowed = domain.endswith((".box.com", ".boxcloud.com", ".boxcdn.net"))
        if request.get_method() != "GET" or target.scheme != "https" or not allowed:
            return None
        return super().redirect_request(request, fp, code, message, headers, url)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def find_connector(name):
    # The lookup is read-only, so a Sprite that has just woken gets another try.
    problem = "connector_discovery_failed"
    for attempt in range(3):
        if attempt:
            sleep(1)
        try:
            lookup = subprocess.run(["sprite-env", "connectors", "find", name],
                                    capture_output=True, timeout=15)
            info = json.loads(lookup.stdout)
        except subprocess.TimeoutExpired:
            problem = "connector_lookup_timed_out"
        except ValueError:
            problem = "connector_discovery_failed"
        else:
            if isinstance(info, dict):
                return info
            problem = "connector_discovery_failed"
    raise ConnectorError(problem)


def connected_gateway(info):
    match = info.get("match")
    if match != "connected":
        raise ConnectorError(match if match in {"restricted", "available", "none"} else "discovery_failed")
    base = info["connector"]["gateway_base_url"].rstrip("/")
    parsed = urlsplit(base)
    if ((parsed.scheme, parsed.netloc) != ("http", "sprite.internal") or parsed.query or parsed.fragment
            or not parsed.path.startswith("/v1/gateway/")):
        raise ConnectorError("unexpected_gateway_address")
    return base


def gateway(name):
    return connected_gateway(find_connector(name))


def groq_connector():
    for query in (GROQ_API, "api.groq.com", "groq"):
        info = find_connector(query)
        if info.get("match") in {"connected", "restricted"}:
            break
    base = connected_gateway(info)
    connector = info["connector"]
    upstream = connector.get("base_api_url")
    if upstream is not None and (not isinstance(upstream, str) or upstream.rstrip("/") != GROQ_API):
        raise ConnectorError("groq_connector_base_mismatch")
    name = connector.get("name") or connector.get("label") or connector.get("display_name")
    if not name:
        lookup = subprocess.run(["sprite-env", "connectors", "list"], capture_output=True, timeout=15)
        entries = json.loads(lookup.stdout)["connections"]
        known = next((item for item in entries if item.get("gateway_base_url", "").rstrip("/") == base), {})
        name = known.get("name") or known.get("label") or known.get("display_name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ /:-]{0,119}", name):
        raise ConnectorError("custom_connector_name_unavailable")
    return name, base


def send(url, *, data=None, headers=None, box_download=False):
    redirect = BoxRedirect() if box_download else NoRedirect()
    try:
        with build_opener(ProxyHandler({}), redirect).open(
            Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})}), timeout=45
        ) as response:
            body = response.read(131073)
            if len(body) > 131072:
                raise ConnectorError("unexpected_response_size")
            return body
    except HTTPError as exc:
        exc.close()
        raise ConnectorError(f"connector_http_{exc.code}") from None
    except (URLError, OSError):
        raise ConnectorError("connector_transport_failed") from None


def box_upload(variant, filename, folder_id):
    from guest import capture, digest, encode

    with TemporaryDirectory() as directory:
        path = Path(directory) / "recording.json"
        path.write_bytes(encode(capture(variant)))
        archive = path.read_bytes()
        checksum = digest(archive)
        boundary = uuid4().hex
        attrs = json.dumps({"name": filename, "parent": {"id": folder_id}})
        data = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"attributes\"\r\n"
                f"\r\n{attrs}\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                f"filename=\"{filename}\"\r\nContent-Type: application/json\r\n\r\n").encode()
        reply = json.loads(send(gateway("box") + "/upload/files/content", data=(
            data + archive + f"\r\n--{boundary}--\r\n".encode()
        ), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}))
        entry, = reply["entries"]
        file_id = entry["id"]
        if not isinstance(file_id, str) or not file_id.isdecimal():
            raise ConnectorError("missing_box_file_id")
        path.unlink()
    return {"file_id": file_id, "archive_sha256": checksum, "local_file_cleared": not path.exists()}


def box_download(file_id):
    if not isinstance(file_id, str) or not file_id.isdecimal():
        raise ConnectorError("invalid_box_file_id")
    blob = send(gateway("box") + f"/2.0/files/{file_id}/content", box_download=True)
    return {"archive_b64": base64.b64encode(blob).decode("ascii")}


def choose_test(provider, model, complaint):
    system = (
        "Select one diagnostic test for Trip Kitty from the user's complaint. "
        "settle_total checks how much each person owes, csv_rows checks exported records, "
        "and page_text checks text displayed on a page. Reply with a JSON object with "
        'exactly one key, "type", whose value is one of those three test names. Use raw JSON.'
    )
    name, base = groq_connector()
    # The gateway appends relative paths to the connector's configured base.
    listed_start = monotonic()
    try:
        models = json.loads(send(base + "/models"))["data"]
    except ConnectorError as exc:
        raise ConnectorError(f"groq_models_{exc}") from None
    if not any(item.get("id") == model for item in models):
        raise ConnectorError("configured_model_not_listed")
    evidence = {"connector_name": name, "model_listed": True,
                "model_list_seconds": round(monotonic() - listed_start, 3)}
    data = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": complaint}],
            "response_format": {"type": "json_object"}, "max_completion_tokens": 2048,
            "reasoning_effort": "low", "include_reasoning": False}
    started = monotonic()
    try:
        reply = json.loads(send(base + "/chat/completions", data=json.dumps(data).encode(),
                                headers={"Content-Type": "application/json"}))
    except ConnectorError as exc:
        raise ConnectorError(f"model_completion_{exc}") from None
    call_seconds = round(monotonic() - started, 3)
    text = reply["choices"][0]["message"]["content"]
    try:
        test = json.loads(text)
    except (TypeError, ValueError):
        raise ConnectorError("model_output_not_json") from None
    if not isinstance(test, dict) or set(test) != {"type"} or test["type"] not in (
        "settle_total", "csv_rows", "page_text"
    ):
        raise ConnectorError("model_output_outside_allowlist")
    model_id = reply.get("model", "")
    response_id = reply.get("id", "")
    if not (isinstance(model_id, str) and re.fullmatch(MODEL_ID_PATTERN, model_id)
            and isinstance(response_id, str) and re.fullmatch(r"[\w.-]{1,160}", response_id)):
        raise ConnectorError("model_response_missing_identity")
    if model_id != model:
        raise ConnectorError("unexpected_response_model")
    return {"test": test, "provider": provider, "model": model_id, "response_id": response_id,
            "model_call_seconds": call_seconds, **evidence}


if __name__ == "__main__":
    actions = {"box_upload": box_upload, "box_download": box_download, "choose_test": choose_test}
    try:
        print(json.dumps(actions[sys.argv[1]](*json.loads(sys.argv[2]))))
    except ConnectorError as exc:
        print(json.dumps({"connector_error": str(exc)}))
    except (KeyError, ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
        print(json.dumps({"connector_error": "invalid_connector_response"}))
