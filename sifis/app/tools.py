"""The tools Sifis can use, and the fixed rules for what it may change.

The rules here are code, not prompt text: the model can ask for anything,
but only what these tables allow is carried out, and risky actions wait
for a confirm button that only the owner can press.
"""

import threading
import time
import json

# Domains and services Sifis may run straight away.
SAFE = {
    "light": {"turn_on", "turn_off", "toggle"},
    "fan": {"turn_on", "turn_off", "toggle", "set_percentage"},
    "media_player": {
        "turn_on", "turn_off", "media_play", "media_pause", "media_stop",
        "media_next_track", "media_previous_track", "volume_set", "volume_mute",
    },
    "scene": {"turn_on"},
    "climate": {"set_temperature", "set_hvac_mode", "turn_on", "turn_off"},
    # Blinds and shades only; garage doors, gates and doors need a confirm.
    "cover": {"open_cover", "close_cover", "stop_cover", "set_cover_position"},
}

# Domains and services that need the owner to press Confirm first.
CONFIRM = {
    "lock": {"lock", "unlock"},
    "alarm_control_panel": {"alarm_arm_away", "alarm_arm_home", "alarm_arm_night", "alarm_disarm"},
    "valve": {"open_valve", "close_valve"},
    "switch": {"turn_on", "turn_off"},
    "cover": {"open_cover", "close_cover", "stop_cover", "set_cover_position"},
}
RISKY_COVER_CLASSES = {"garage", "gate", "door"}

# Anything else on an entity also goes to the owner's Confirm button, except these.
NEVER_DOMAINS = {"update"}
NEVER_WORDS = ("delete", "remove", "reload", "restart", "reboot", "shutdown", "install",
               "factory", "reset", "purge", "uninstall")

# Garage doors: the openers are pulse scripts (one press opens or closes, like the wall
# button), so Sifis drives them only through the garage_door tool, which checks the door
# sensor first. No confirmation, by the owner's choice.
GARAGE_DOORS = {
    "west": {"pulse": "script.garage_west_pulse", "relay": "switch.relay_switch_1",
             "sensor": "binary_sensor.west_garage_door_status", "name": "west garage door"},
    "east": {"pulse": "script.garage_east_pulse", "relay": "switch.relay_switch_2",
             "sensor": "binary_sensor.east_garage_door_status", "name": "east garage door"},
}
GARAGE_ENTITIES = {e for d in GARAGE_DOORS.values() for e in (d["pulse"], d["relay"])}
GARAGE_WAIT_SEC = 10
GARAGE_CHECK_SEC = 45

# Data keys the model may pass along with a service call.
ALLOWED_DATA = {"brightness_pct", "color_temp_kelvin", "rgb_color", "percentage",
                "volume_level", "is_volume_muted", "temperature", "target_temp_low",
                "target_temp_high", "hvac_mode", "position", "transition",
                "value", "option"}

CLIMATE_LIMITS = {"°F": (60, 80), "°C": (15, 27)}

DOOR_CLASSES = {"door", "window", "garage_door", "opening"}
ALERT_CLASSES = {"moisture", "smoke", "gas", "carbon_monoxide", "safety", "problem"}

TOOLS = [
    {
        "name": "house_overview",
        "description": (
            "Live summary of the house: who is home, open doors and windows, unlocked locks, "
            "open garage doors, alarm state, active leak/smoke/gas/CO alarms and the weather. "
            "Use this first for questions like 'what's open?', 'who's home?' or 'is everything OK?'."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "find_entities",
        "description": (
            "Search Home Assistant entities by words in their name or entity ID, optionally limited "
            "to a domain (light, sensor, lock, ...) or an area name. Returns up to 40 matches with "
            "their current state. Use it to find the right entity before reading or controlling it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Words to match, e.g. 'kitchen light'. May be empty."},
                "domain": {"type": "string", "description": "Optional domain, e.g. 'light'."},
                "area": {"type": "string", "description": "Optional area name, e.g. 'Kitchen'."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_entity",
        "description": "Current state and attributes of one entity.",
        "input_schema": {
            "type": "object",
            "properties": {"entity_id": {"type": "string"}},
            "required": ["entity_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_history",
        "description": "State changes of one entity over the last N hours (max 72), oldest first.",
        "input_schema": {
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "hours": {"type": "integer", "minimum": 1, "maximum": 72},
            },
            "required": ["entity_id", "hours"],
            "additionalProperties": False,
        },
    },
    {
        "name": "control",
        "description": (
            "Run a Home Assistant action on one entity, e.g. light.turn_on. Lights, fans, media, "
            "scenes, blinds and climate (within comfort limits) run at once. Most other actions "
            "(locks, the alarm, valves, switches, scripts, buttons, ...) send the owner a Confirm "
            "button in Telegram instead and only run if they press it; tell them it is waiting for "
            "their confirmation. A few system actions are refused. Garage doors: use garage_door."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "service": {"type": "string", "description": "Service name without the domain, e.g. 'turn_on'."},
                "data": {"type": "object", "description": "Optional extra data, e.g. {\"brightness_pct\": 40}."},
            },
            "required": ["entity_id", "service"],
            "additionalProperties": False,
        },
    },
    {
        "name": "garage_door",
        "description": (
            "Open or close the west or east garage door. Runs at once, no confirmation. It checks "
            "the door sensor first (the opener toggles, so it won't press if the door is already "
            "where asked) and reports whether the door moved."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "door": {"type": "string", "enum": ["west", "east"]},
                "action": {"type": "string", "enum": ["open", "close"]},
            },
            "required": ["door", "action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "remember",
        "description": (
            "Save a lasting fact or preference the owner told you (e.g. 'kitchen lights means island, "
            "sink and valance'). Ask before saving anything you inferred yourself."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"fact": {"type": "string"}},
            "required": ["fact"],
            "additionalProperties": False,
        },
    },
    {
        "name": "forget",
        "description": "Delete a saved memory by its number, when the owner asks.",
        "input_schema": {
            "type": "object",
            "properties": {"number": {"type": "integer"}},
            "required": ["number"],
            "additionalProperties": False,
        },
    },
]


def _name(s):
    return s.get("attributes", {}).get("friendly_name") or s["entity_id"]


def _short(s):
    out = {"entity_id": s["entity_id"], "name": _name(s), "state": s["state"]}
    unit = s.get("attributes", {}).get("unit_of_measurement")
    if unit:
        out["unit"] = unit
    return out


class Toolbox:
    def __init__(self, ha, memory, request_confirmation, notify=None):
        self.ha = ha
        self.notify = notify or (lambda text: None)
        self.memory = memory
        self.request_confirmation = request_confirmation
        self._temp_unit = None

    def run(self, name, args):
        try:
            handler = getattr(self, f"t_{name}")
        except AttributeError:
            return {"error": f"unknown tool {name}"}
        try:
            return handler(**args)
        except Exception as e:  # report to the model rather than crash the turn
            return {"error": f"{type(e).__name__}: {e}"}

    # --- read tools -------------------------------------------------------

    def t_house_overview(self):
        states = self.ha.states()
        out = {"people": [], "open": [], "unlocked": [], "garage_open": [],
               "alarm": [], "active_alarms": [], "weather": None}
        for s in states:
            eid, st = s["entity_id"], s["state"]
            domain = eid.split(".")[0]
            dc = s.get("attributes", {}).get("device_class")
            if domain == "person":
                out["people"].append({"name": _name(s), "where": st})
            elif domain == "binary_sensor" and dc in DOOR_CLASSES and st == "on":
                out["open"].append(_name(s))
            elif domain == "binary_sensor" and dc in ALERT_CLASSES and st == "on":
                out["active_alarms"].append(_name(s))
            elif domain == "lock" and st in ("unlocked", "open", "opening", "unlocking", "jammed"):
                out["unlocked"].append({"name": _name(s), "state": st})
            elif domain == "cover" and dc in RISKY_COVER_CLASSES and st in ("open", "opening"):
                out["garage_open"].append(_name(s))
            elif domain == "alarm_control_panel":
                out["alarm"].append({"name": _name(s), "state": st})
            elif domain == "weather" and out["weather"] is None:
                a = s.get("attributes", {})
                out["weather"] = {"condition": st, "temperature": a.get("temperature"),
                                  "unit": a.get("temperature_unit")}
        return out

    def t_find_entities(self, query, domain=None, area=None):
        states = self.ha.states()
        if area:
            ids = json.loads(self.ha.template(
                "{{ area_entities(%s) | tojson }}" % json.dumps(area)) or "[]")
            # area_entities misses entities that only inherit the area from their device
            dev_ids = json.loads(self.ha.template(
                "{{ area_devices(%s) | map('device_entities') | sum(start=[]) | tojson }}"
                % json.dumps(area)) or "[]")
            allowed = set(ids) | set(dev_ids)
            states = [s for s in states if s["entity_id"] in allowed]
        if domain:
            states = [s for s in states if s["entity_id"].startswith(domain + ".")]
        words = [w for w in query.lower().split() if w]
        hits = [s for s in states
                if all(w in (s["entity_id"] + " " + _name(s)).lower() for w in words)]
        return {"count": len(hits), "matches": [_short(s) for s in hits[:40]]}

    def t_get_entity(self, entity_id):
        s = self.ha.state(entity_id)
        attrs = {k: v for k, v in s.get("attributes", {}).items()
                 if k not in ("entity_picture", "icon", "supported_features", "effect_list")}
        text = json.dumps(attrs, default=str)
        if len(text) > 4000:
            attrs = {"note": "attributes too long; truncated", "keys": list(attrs)[:60]}
        return {"entity_id": entity_id, "state": s["state"], "attributes": attrs,
                "last_changed": s.get("last_changed")}

    def t_get_history(self, entity_id, hours):
        rows = self.ha.history(entity_id, min(max(hours, 1), 72))
        changes = [{"state": r.get("state"), "at": r.get("last_changed")} for r in rows]
        if len(changes) > 150:
            changes = changes[-150:]
            return {"note": "only the last 150 changes", "changes": changes}
        return {"changes": changes}

    # --- control ----------------------------------------------------------

    def _temp_limits(self):
        if self._temp_unit is None:
            self._temp_unit = self.ha.config().get("unit_system", {}).get("temperature", "°C")
        return CLIMATE_LIMITS.get(self._temp_unit, CLIMATE_LIMITS["°C"])

    def check_action(self, entity_id, service, data):
        """Return (decision, reason): decision is 'run', 'confirm' or 'refuse'."""
        if "." not in entity_id:
            return "refuse", "not an entity id"
        domain = entity_id.split(".")[0]
        if entity_id in GARAGE_ENTITIES:
            return "refuse", "use the garage_door tool for the garage doors"
        bad = set(data) - ALLOWED_DATA
        if bad:
            return "refuse", f"data keys not allowed: {sorted(bad)}"
        if domain == "climate":
            lo, hi = self._temp_limits()
            for k in ("temperature", "target_temp_low", "target_temp_high"):
                if k in data and not (lo <= float(data[k]) <= hi):
                    return "refuse", f"{k} must be between {lo} and {hi}"
        if domain == "cover":
            dc = self.ha.state(entity_id).get("attributes", {}).get("device_class")
            if dc in RISKY_COVER_CLASSES or dc is None:
                if service in CONFIRM["cover"]:
                    return "confirm", "garage doors, gates and doors need confirmation"
                return "refuse", f"{service} is not allowed on {entity_id}"
        if service in SAFE.get(domain, set()):
            return "run", ""
        if service in CONFIRM.get(domain, set()):
            return "confirm", f"{domain} actions need confirmation"
        if domain in NEVER_DOMAINS or any(w in service.lower() for w in NEVER_WORDS):
            return "refuse", f"{domain}.{service} is a system action Sifis may not run"
        return "confirm", f"{domain}.{service} isn't on the run-at-once list, so it needs confirmation"

    def t_control(self, entity_id, service, data=None):
        data = dict(data or {})
        decision, reason = self.check_action(entity_id, service, data)
        if decision == "refuse":
            return {"refused": reason}
        if decision == "confirm":
            label = _name(self.ha.state(entity_id))
            self.request_confirmation(entity_id, service, data, label)
            return {"status": "waiting for the owner to press Confirm", "reason": reason}
        return self.execute(entity_id, service, data)

    def execute(self, entity_id, service, data):
        domain = entity_id.split(".")[0]
        self.ha.call_service(domain, service, {"entity_id": entity_id, **data})
        new = self.ha.state(entity_id)
        return {"done": f"{domain}.{service}", "entity_id": entity_id, "state_now": new["state"]}

    def t_garage_door(self, door, action):
        g = GARAGE_DOORS.get(door)
        if not g or action not in ("open", "close"):
            return {"refused": "door must be west or east, action open or close"}
        want = "on" if action == "open" else "off"
        now = self.ha.state(g["sensor"])["state"]
        if now not in ("on", "off"):
            return {"refused": f"the {g['name']} sensor reads {now}, so I can't tell where the "
                               "door is; not pressing the opener blind"}
        if now == want:
            return {"done": f"nothing to do: the {g['name']} is already {action}{'d' if action == 'close' else ''}"}
        self.ha.call_service("script", "turn_on", {"entity_id": g["pulse"]})
        for _ in range(GARAGE_WAIT_SEC):
            time.sleep(1)
            if self.ha.state(g["sensor"])["state"] == want:
                return {"done": f"the {g['name']} is {'open' if want == 'on' else 'closed'}"}
        threading.Thread(target=self._garage_follow_up, args=(g, action, want), daemon=True).start()
        return {"done": f"pressed the {g['name']} opener; the sensor hasn't confirmed {action} yet "
                        f"(closing can take a while). I'll message the owner in Telegram if it "
                        f"doesn't {action}."}

    def _garage_follow_up(self, g, action, want):
        time.sleep(GARAGE_CHECK_SEC - GARAGE_WAIT_SEC)
        try:
            st = self.ha.state(g["sensor"])["state"]
        except Exception:
            st = "unknown"
        if st != want:
            self.notify(f"⚠️ I pressed the {g['name']} opener to {action} it, but its sensor still "
                        f"reads {'open' if st == 'on' else 'closed' if st == 'off' else st} after "
                        f"{GARAGE_CHECK_SEC} s. Please check it.")

    # --- memory -----------------------------------------------------------

    def t_remember(self, fact):
        n = self.memory.add(fact)
        return {"saved_as": n}

    def t_forget(self, number):
        return {"deleted": self.memory.remove(number)}
