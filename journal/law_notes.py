"""What does Law and Disorder write in the journal? (0.96.274)

The 9 December 2026 update changed how crime, notoriety, prison and criminal systems work, but its patch notes do not say what the journal and
Status.json now contain. Rather than guess, this writes down what really arrives, so the next diagnostics zip shows it and the missing features
(the wanted level of the system you are about to jump to, crime tiers, prison) can be built on facts.

It keeps, in data/law_notes.jsonl (on this PC; it only leaves in a diagnostics zip you send yourself):
  * a few whole journal lines of every event whose name looks like crime, bounty, notoriety, prison, fines, warrants, interdiction, pirates...
    (the lines STARLING ignores included): first 4 of each name, and all of the crime and payment ones up to a limit
  * each different (government, security) pair seen in a jump, with the system's name: this shows what a "Criminal" system looks like
  * each different Status.json LegalState word and each different legal status of a ship you target
Never logged: your commander name or anything typed by you. A whole line is kept, so it holds system, faction and ship names, as every diagnostics
zip does. No switch: it only writes a small file (about 500 lines at most) and does nothing else."""
import json
import re
import threading
import time
from pathlib import Path

from core.logger import get_logger

log = get_logger("lawnotes")

LOOKS_LIKE = re.compile(r"crim|bount|notori|prison|surrender|omnipol|wanted|enforc|pirat|extort|jail|clean|impound|warrant|interdict|"
                        r"legal|authority|demand|manifest|reputation|jurisdict|loan|rebuy|scanned", re.IGNORECASE)
ALWAYS = {"CommitCrime", "CrimeConfirm", "PayFines", "PayLegacyFines", "PayBounties", "CrimeBountyPayoff", "Died", "Resurrect", "Interdicted", "Interdiction"}
SAMPLES_PER_NAME = 4
SAMPLES_FOR_ALWAYS = 40
MAX_LINES = 500
MAX_LINE_CHARS = 1500
BORING = {"Scan", "ScanBaryCentre", "ScanOrganic", "FSSSignalDiscovered", "FSSDiscoveryScan", "FSSAllBodiesFound",
          "SAASignalsFound", "SAAScanComplete", "FSSBodySignals", "DiscoveryScan"}
GOVERNMENT_SAMPLES = 40


class LawNotes:
    def __init__(self, path, enabled=None, clock=time.time):
        self.path = Path(path) if path else None
        self.enabled = enabled or (lambda: True)
        self.clock = clock
        self._counts = {}
        self._seen = set()           # (kind, value) pairs written already
        self._written = 0
        self._lock = threading.Lock()
        if self.path is not None:
            try:
                with open(self.path, encoding="utf-8") as handle:
                    self._written = sum(1 for _ in handle)
            except OSError:
                self._written = 0

    # ---- feeds ----
    def on_line(self, name, line, silent=False):
        """Every raw journal line (the processor's line listener)."""
        if not name or not self.enabled():
            return
        if name in ("FSDJump", "Location", "CarrierJump"):
            self._government(line)
            return
        if name == "ShipTargeted":                      # one line for each different legal status, not every target
            self._targeted(line)
            return
        if name not in ALWAYS and (name in BORING or not LOOKS_LIKE.search(name)):
            return
        limit = SAMPLES_FOR_ALWAYS if name in ALWAYS else SAMPLES_PER_NAME
        with self._lock:
            seen = self._counts.get(name, 0)
            if seen >= limit:
                return
            self._counts[name] = seen + 1
        self._write({"note": "journal line", "event": name, "silent": bool(silent), "line": line.strip()[:MAX_LINE_CHARS]})

    def on_status(self, state):
        """After every Status.json read: each different LegalState word."""
        word = getattr(state, "legal_state", None)
        if word and self._first("legal", word):
            self._write({"note": "Status.json LegalState", "value": word})

    def note(self, item):
        """Somebody else's note (the clean watch's credit drops): written as it is, within the same 500 line cap."""
        if self.enabled() and isinstance(item, dict):
            self._write(dict(item))

    # ---- helpers ----
    def _government(self, line):
        try:
            entry = json.loads(line)
        except ValueError:
            return
        pair = (str(entry.get("SystemGovernment") or ""), str(entry.get("SystemSecurity") or ""))
        if not any(pair):
            return
        with self._lock:
            if len(self._seen) > GOVERNMENT_SAMPLES * 4:
                return
        if self._first("gov", pair):
            self._write({"note": "system government and security", "StarSystem": entry.get("StarSystem"), "SystemGovernment": pair[0],
                         "SystemGovernment_Localised": entry.get("SystemGovernment_Localised"), "SystemSecurity": pair[1],
                         "SystemSecurity_Localised": entry.get("SystemSecurity_Localised"), "Wanted": entry.get("Wanted"),
                         "keys": sorted(entry)})

    def _targeted(self, line):
        try:
            entry = json.loads(line)
        except ValueError:
            return
        status = str(entry.get("LegalStatus") or "")
        if status and self._first("targeted", status):
            self._write({"note": "ship targeted, new legal status", "LegalStatus": status, "keys": sorted(entry),
                         "Bounty": entry.get("Bounty"), "ScanStage": entry.get("ScanStage")})

    def _first(self, kind, value):
        key = (kind, value)
        with self._lock:
            if key in self._seen:
                return False
            self._seen.add(key)
            return True

    def _write(self, item):
        if self.path is None:
            return
        with self._lock:
            if self._written >= MAX_LINES:
                return
            self._written += 1
        item["when"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.clock()))
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
        except OSError:
            log.debug("Could not write the law notes", exc_info=True)
