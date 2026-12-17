"""Sifis's long-term memory: a numbered list of facts kept in the app's /data folder."""

import json
import os
import threading

PATH = os.environ.get("SIFIS_MEMORY", "/data/memory.json")


class Memory:
    def __init__(self, path=PATH):
        self.path = path
        self.lock = threading.Lock()
        try:
            with open(path) as f:
                self.facts = json.load(f)
        except FileNotFoundError:
            self.facts = []

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.facts, f, indent=1)
        os.replace(tmp, self.path)

    def add(self, fact):
        with self.lock:
            n = max((f["n"] for f in self.facts), default=0) + 1
            self.facts.append({"n": n, "fact": fact.strip()})
            self._save()
            return n

    def remove(self, n):
        with self.lock:
            before = len(self.facts)
            self.facts = [f for f in self.facts if f["n"] != n]
            self._save()
            return before != len(self.facts)

    def as_text(self):
        if not self.facts:
            return "(nothing saved yet)"
        return "\n".join(f"{f['n']}. {f['fact']}" for f in self.facts)
