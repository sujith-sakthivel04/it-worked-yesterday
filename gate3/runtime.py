"""Common worker for the live controller and the local test server."""

import json
from threading import Event, Thread
from time import monotonic, sleep

from gate1.connectors import ConnectorError
from gate2.fixtures import TEST, encode
from gate3.apply import BUSY_SECONDS, DECIDE_SECONDS, Application, plan
from gate3.investigate import Cancelled, ComputerUnavailable, Investigator
from gate3.memory import Memory
from gate3.queue import CASE_SECONDS
from gate3.recorded import scrub
from gate3.scenario import DAYS, EvidenceError, freeze


class Supervisor:
    def __init__(self, launch):
        self.launch = launch
        self.done = Event()

    def start(self):
        self.done.clear()
        self.thread = Thread(target=self.poll, daemon=True)
        self.thread.start()

    def poll(self):
        delay = .5
        while not self.done.is_set():
            try:
                self.launch()
            except Exception:
                delay = min(60, delay * 2)
            else:
                delay = .5
            self.done.wait(delay)

    def stop(self):
        self.done.set()
        self.thread.join(timeout=1)


def load_recorded(path):
    if path.is_file():
        return json.loads(path.read_bytes())


PAUSES = (2, 5)  # Seconds between tries when Box does not answer.


class BoxUnavailable(Exception):
    """Box did not answer after every permitted try."""


def frozen(box_factory, baseline, case_id, selection, check):
    # A repeated upload finds the identical file. A hash mismatch is never retried.
    for pause in (*PAUSES, None):
        try:
            box = box_factory()
            return box, freeze(box, baseline, case_id, selection)
        except ConnectorError as exc:
            if pause is None:
                raise BoxUnavailable(str(exc)) from None
            sleep(pause)
            check()


class Runtime:
    def __init__(self, queue, box_factory, model, lab_factory, baseline, original, *, hold, secret=""):
        self.queue, self.box_factory, self.model, self.lab_factory = queue, box_factory, model, lab_factory
        self.baseline, self.original, self.hold, self.secret = baseline, original, hold, secret

    def decided(self, case_id, check, pause):
        until = self.queue.ask(case_id, DECIDE_SECONDS, BUSY_SECONDS)
        while self.queue.clock() < until:
            check()
            if choice := self.queue.decision(case_id):
                return choice
            pause(.4)
        return self.queue.decision(case_id)

    def work(self):
        job, recovery = self.queue.claim()
        if job is None:
            return False
        case_id = job["id"]
        deadline = monotonic() + CASE_SECONDS - 25
        selection = json.loads(job["selection"])
        lab = self.lab_factory(case_id, selection["day"], deadline)

        def check():
            if self.queue.cancelled(case_id):
                raise Cancelled
            if monotonic() >= deadline:
                raise TimeoutError

        def emit(kind, **fields):
            self.queue.emit(case_id, kind, **fields)

        lab.report = lambda **fields: emit("terminal", **fields)
        state = "FAILED"
        output = {"message": "The worker stopped before it could verify the case."}
        box = None
        try:
            self.hold("--for", "10m")
            check()
            if recovery and self.queue.start_again(case_id):
                lab.cleanup()  # Whatever the last worker left open goes first.
                recovery = False
            if recovery and job["kind"] == "apply":
                output["message"] = "The worker restarted. I deleted your copy. The shared app didn't change."
            elif job["kind"] == "apply":
                wanted = plan(*self.queue.source(case_id))
                engine = Application(lab, emit, check, lambda check, pause: self.decided(case_id, check, pause))
                output = scrub(engine.run(6, wanted), self.secret)
                state = "CLOSED" if output["outcome"] in ("kept", "undone") else "FAILED"
            elif recovery:
                output["message"] = "The worker restarted. I closed its computer, but could not finish the interrupted case."
            else:
                emit("state", state="FREEZING", message="I am checking the frozen replies from the simulated service.")
                box, recordings = frozen(self.box_factory, self.baseline, case_id, selection, check)
                check()
                engine = Investigator(lab, self.model, self.original, emit, check, secret=self.secret,
                                      memory=Memory(box, case_id, self.secret), ahead=True)
                output = scrub(engine.run((1, 2, 3, 4, 5, 6), recordings, job["complaint"]), self.secret)
                state = {"not_sure": "NOT_SURE", "cannot_reproduce": "CANNOT_REPRODUCE"}.get(output["verdict"], "CLOSED")
        except Cancelled:
            state, output = "CANCELLED", {"message": "I cancelled the case and closed its computer."}
        except ComputerUnavailable:
            state, output = "NOT_SURE", {"verdict": "not_sure", "reason": "computer_unavailable",
                "message": "The temporary computer could not start under the hosting limits. Watch a recorded case.",
                "missing_evidence": "I could not run the checks on a temporary computer."}
        except BoxUnavailable as exc:
            state, output = "NOT_SURE", {"message": "Box did not answer after three tries. I stopped without guessing.",
                                         "missing_evidence": "The saved replies in Box could not be reached.",
                                         "verdict": "not_sure", "reason": "box_unavailable", "box_error": str(exc)}
        except (EvidenceError, ConnectorError):
            state, output = "NOT_SURE", {"message": "I could not verify a recording. I stopped without using it.",
                                         "missing_evidence": "An archived reply or its matching hash is unavailable.",
                                         "verdict": "not_sure"}
        except TimeoutError:
            output = {"message": "The case reached its time limit before the result could be verified."}
        except Exception:
            output = {"message": "The case stopped because a required operation could not be verified."}
        finally:
            try:
                lab.cleanup()
            except Exception:
                self.queue.cleanup_failed(case_id)
                cleanup_ok = False
            else:
                self.queue.cleanup_succeeded()
                cleanup_ok = True
            finally:
                try:
                    self.hold("--release")
                except Exception:
                    pass
        if cleanup_ok:
            if self.queue.cancelled(case_id):
                state, output = "CANCELLED", {"message": "I cancelled the case and closed its computer."}
            if box is not None:
                try:
                    event_log = self.queue.public(case_id, 0)["events"]
                    artifact = {"id": case_id, "state": state, "test": TEST, "lock_code": job["lock_code"],
                                "selection": selection, "checkpoints": DAYS[selection["day"]], "events": event_log, **output}
                    box.upload(f"iwy-gate3-case-{case_id}.json", encode(artifact))
                except Exception:
                    self.queue.emit(case_id, "notice", message="I could not save the case in Box. The measured evidence remains here.")
            self.queue.finish(case_id, state, output)
        return True
