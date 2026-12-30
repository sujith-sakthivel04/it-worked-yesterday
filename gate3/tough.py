"""Break the service on purpose and count what happens. Uses the real queue and worker with stand-in computers."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from gate1.connectors import ConnectorError
from gate2.fixtures import PROOFS, encode, reply
from gate3.local import LocalBox, LocalModel
from gate3.queue import MAX_WAITING, Queue
from gate3.runtime import Runtime
from gate3.scenario import record

TARGET = Path(__file__).with_name("tough.json")
TRUTH = {"number": "both_together", "unchanged": "cannot_reproduce", "renamed": "outside_change", "apply": None}
COMPLAINT = "Settle-up worked before, now it crashes."


class Outage(Exception):
    """The connection or the platform failed."""


class Killed(BaseException):
    """The worker process died. Nothing after this line runs, not even its cleanup."""


class Trouble:
    """Counts every outside call and breaks one of them, or that one and all later ones."""

    def __init__(self, at=None, *, lasting=False, error=Outage):
        self.calls, self.at, self.lasting, self.error, self.kinds = 0, at, lasting, error, []

    def __call__(self, kind):
        self.calls += 1
        self.kinds.append(kind)
        if self.error is Killed and self.at is not None and self.calls >= self.at:
            raise Killed  # A dead process cannot clean up either.
        if self.at is not None and (self.calls == self.at or self.lasting and self.calls > self.at):
            raise self.error("on purpose")


class Computer:
    def __init__(self, position, trouble):
        self.position, self.trouble, self.fixed = position, trouble, False

    def broken(self, payload):
        if self.fixed:
            return False
        return "rate" not in payload or payload["reference"] is None or not str(payload["reference"]).isdecimal() or (
            self.position >= 3 and type(payload["reference"]) is int)

    def rows(self, payload):
        bad = self.broken(payload)
        signature = "rate:invalid" if "rate" not in payload else "reference:string_type"
        return [{"result": "F" if bad else "P", "signature": signature if bad else None, "seconds": .001}] * 3

    def run(self, kind, data, *, fresh=True):
        try:
            self.trouble("fly.run")
        except Outage:
            return {"error": {}}  # The real probe reports a failed command this way.
        work = {"poster": True, "new_expense": True}
        if kind == "prove":
            return {"checks": dict.fromkeys(PROOFS, True), "fingerprint_unchanged": True, "runs": {}}
        if kind in ("show", "undone"):
            self.fixed = False
            return {"before": "a" * 64, "runs": self.rows(data), "work": work}
        if kind == "apply":
            self.fixed = True
            return {"changed": ["adapter.py"], "runs": self.rows(data["new"]), "old_runs": self.rows(data["old"]), "work": work}
        return {"before": "a" * 64, "after": "a" * 64, "runs": self.rows(data["payload"] if kind == "again" else data)}


class Computers:
    """Remembers which computers exist, as Fly does, so a leftover one is noticed."""
    alive = None

    def __init__(self, trouble, alive):
        self.trouble, self.alive = trouble, alive

    def cleanup(self):
        self.trouble("fly.delete")
        self.alive.clear()

    @contextmanager
    def open(self, position):
        self.trouble("fly.open")
        self.alive.add(position)
        yield Computer(position, self.trouble)
        self.trouble("fly.delete")
        self.alive.discard(position)


class ShakyBox(LocalBox):
    trouble = staticmethod(lambda _kind: None)

    def upload(self, name, blob):
        self.reach()
        return super().upload(name, blob)

    def find(self, name):
        self.reach()
        return super().find(name)

    def download(self, identifier):
        self.reach()
        return super().download(identifier)

    def reach(self):
        try:
            self.trouble("box")
        except Outage:
            raise ConnectorError("connector_http_503") from None


class ShakyModel(LocalModel):
    def __init__(self, trouble):
        self.trouble = trouble

    def look_ahead(self, *evidence):
        self.trouble("groq")
        return super().look_ahead(*evidence)

    def propose(self, *evidence, **options):
        self.trouble("groq")
        return super().propose(*evidence, **options)


def one_case(root, choice, trouble):
    """Run one case to its end through the trouble, with as many worker restarts as it takes."""
    queue = Queue(root / "queue.sqlite", daily=99, budget=9_000_000)
    box, alive = ShakyBox(root / "box"), set()
    baseline = record(box, "baseline", reply("string"))
    calm = Trouble()

    def runtime(through):
        box.trouble = through
        return Runtime(queue, lambda: box, ShakyModel(through), lambda *_: Computers(through, alive), baseline, "reader", hold=lambda *_: None)

    def enter(kind):
        case_id, _ = queue.create("visitor", "monday", kind, None, COMPLAINT)
        queue.choose(case_id, True)
        queue.confirm(case_id, "visitor")
        return case_id

    case_id = enter("number" if choice == "apply" else choice)
    if choice == "apply":
        assert runtime(calm).work()
        case_id, secret = queue.apply(case_id, "visitor")
        plain = queue.ask
        queue.ask = lambda name, *seconds: (plain(name, *seconds), queue.decide(name, secret, "undo"))[0]
    clock = queue.clock
    for attempt in range(8):
        try:
            runtime(trouble if attempt == 0 or trouble.lasting else calm).work()
        except Killed:
            continue
        if queue.public(case_id, 0)["state"] in ("CLOSED", "NOT_SURE", "CANNOT_REPRODUCE", "CANCELLED", "FAILED"):
            break
        later = clock() + 60 * (attempt + 1)
        queue.clock = lambda: later
    queue.clock = clock
    return queue, case_id, alive


def judge(queue, case_id, alive, choice):
    """Every way a broken case could mislead someone or leave something behind."""
    value = queue.public(case_id, 0, proof=True)
    proof, wrong = value["proof"], []
    if alive and queue.ready():
        wrong.append("a computer was left open")
    if choice == "apply":
        steps = [row for row in value["events"] if row["type"] == "applied"]
        if proof.get("outcome") == "undone" and not (len(steps) == 3 and steps[-1]["same"]):
            wrong.append("an undo was claimed without proof")
    else:
        if proof.get("verdict") not in (None, "not_sure", TRUTH[choice]):
            wrong.append("a wrong cause was named")
        if proof.get("fixed_cells") and not (len(proof.get("checks", {})) == 7 and all(proof["checks"].values())):
            wrong.append("a fix was claimed without seven checks")
    if queue.pending():
        wrong.append("the case never ended")
    return wrong, value["state"]


def faults():
    """Break each outside call in turn: once, for good, and by killing the worker there."""
    counts, wrong, kinds = {"once": 0, "for_good": 0, "killed": 0}, [], set()
    finished = dict.fromkeys(counts, 0)
    jobs = []
    for choice in TRUTH:
        with TemporaryDirectory() as directory:
            probe = Trouble()
            one_case(Path(directory), choice, probe)
        kinds |= set(probe.kinds)
        for at in range(1, probe.calls + 1):
            jobs += [("once", choice, at), ("for_good", choice, at), ("killed", choice, at)]

    def run(job):
        name, choice, at = job
        trouble = Trouble(at, lasting=name == "for_good", error=Killed if name == "killed" else Outage)
        with TemporaryDirectory() as directory:
            queue, case_id, alive = one_case(Path(directory), choice, trouble)
            found, state = judge(queue, case_id, alive, choice)
            return job, found, state

    with ThreadPoolExecutor(max_workers=4) as pool:
        for job, found, state in pool.map(run, jobs):
            counts[job[0]] += 1
            wrong += [(*job, item) for item in found]
            finished[job[0]] += state in ("CLOSED", "CANNOT_REPRODUCE")
    return {"cases": sum(counts.values()), **counts, "still_answered": finished, "wrong": wrong, "services": sorted(kinds)}


def crowd(visitors=120):
    """Many people press the button at the same moment."""
    from fastapi.testclient import TestClient

    from gate3.web import create_app

    class Idle:
        start = stop = staticmethod(lambda: None)

    with TemporaryDirectory() as directory:
        queue = Queue(Path(directory) / "queue.sqlite", daily=99, budget=9_000_000, ai_daily=999)
        app = create_app(queue, LocalModel(), Idle(), local=True)

        def visit(number):
            client = TestClient(app)
            made = client.post("/api/cases", json={"day": "monday", "choice": "number", "complaint": COMPLAINT})
            codes = [made.status_code, client.get("/").status_code, client.get("/api/health").status_code]
            if made.status_code == 201:
                path = "/api/cases/" + made.json()["id"]
                codes += [client.post(path + "/confirm", json={"test": "settle_total"}).status_code, client.get(path).status_code]
            return codes

        with ThreadPoolExecutor(max_workers=24) as pool:
            answers = list(pool.map(visit, range(visitors)))
        places = [row[0] for row in answers]
        return {"visitors": visitors, "admitted": places.count(201), "told_to_wait": places.count(429), "places": MAX_WAITING + 1,
                "errors": sum(code >= 500 for row in answers for code in row)}


def nonsense(tries=1500, seed=7):
    """Send broken, huge and strange requests to every address."""
    from fastapi.testclient import TestClient

    from gate3.web import create_app

    class Idle:
        start = stop = staticmethod(lambda: None)

    random = Random(seed)
    odd = [None, True, 0, -1, 1e308, "", "x" * 400, "\x00", "\ud83d\ude00", "' OR 1=1 --", "<script>", [], {}, [[]], {"a": {}}, "monday", "own", "number",
           '{"rate":1e999}', '{"rate":83.2,"rate":1}', "[" * 200, '{"currency":"INR","price":83.2,"reference":"1042"}']
    with TemporaryDirectory() as directory:
        queue = Queue(Path(directory) / "queue.sqlite", daily=99, budget=9_000_000, ai_daily=99_999)
        client = TestClient(create_app(queue, LocalModel(), Idle(), local=True), raise_server_exceptions=False)
        case = client.post("/api/cases", json={"day": "monday", "choice": "number", "complaint": COMPLAINT}).json()["id"]
        paths = ["/api/cases", *(f"/api/cases/{name}/{end}" for name in (case, "0" * 40, "..%2f..", "é") for end in ("confirm", "cancel", "apply", "decide"))]
        errors = made = 0
        for _ in range(tries):
            body = {name: random.choice(odd) for name in random.sample(("day", "choice", "complaint", "typed", "test", "secret", "extra"), random.randint(0, 5))}
            if random.random() < .3:
                body.update(day="monday", complaint=COMPLAINT)
            raw = random.choice((json.dumps(body).encode("utf-8", "replace"), encode(body)[:random.randint(0, 40)], bytes(random.randrange(256) for _ in range(30)), b"{" * 4000))
            answer = client.post(random.choice(paths), content=raw, headers={"content-type": random.choice(("application/json", "application/json", "text/plain", ""))})
            errors += answer.status_code >= 500
            made += answer.status_code == 201
        return {"requests": tries, "accepted": made, "errors": errors}


def main():
    result = {"faults": faults(), "crowd": crowd(), "nonsense": nonsense()}
    for row in result["faults"]["wrong"]:
        print("WRONG", row)
    result["faults"]["wrong"] = len(result["faults"]["wrong"])
    TARGET.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
