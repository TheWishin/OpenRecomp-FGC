"""Local player routing in the runtime's documented controls.ini format."""
import base64
import json
import re

MODES = {
    "one": (1, 0, "auto", "auto"),
    "keyboard_controller": (1, 0, "none", "auto"),
    "controller_keyboard": (2, 0, "auto", "none"),
    "two_keyboards": (1, 2, "none", "none"),
    "two_controllers": (1, 0, "auto", "auto"),
}
KEYSETS = (
    dict(UP="W", DOWN="S", LEFT="A", RIGHT="D", **{"1": "U", "2": "I", "3": "J", "4": "K",
         "1+2": "O", "3+4": "L", "L1": "Y", "R1": "P", "L2": "H", "R2": "SEMICOLON",
         "START": "ENTER", "SELECT": "BACKSPACE"}),
    dict(UP="UP", DOWN="DOWN", LEFT="LEFT", RIGHT="RIGHT", **{"1": "NUM4", "2": "NUM5", "3": "NUM1",
         "4": "NUM2", "1+2": "NUM6", "3+4": "NUM3", "L1": "NUM7", "R1": "NUM8", "L2": "NUM9",
         "R2": "NUM0", "START": "NUMADD", "SELECT": "NUMSUB"}),
)
CLASSIC_KEYS = dict(UP="UP", DOWN="DOWN", LEFT="LEFT", RIGHT="RIGHT", **{"1": "A", "2": "S", "3": "Z", "4": "X",
    "L1": "Q", "R1": "W", "L2": "1", "R2": "2", "START": "ENTER", "SELECT": "TAB"})
SOURCE_ALIASES = {"RETURN": "ENTER", "ESCAPE": "ESC", "BACK": "BACKSPACE", "NUMPLUS": "NUMADD", "NUMMINUS": "NUMSUB"}
# Standard Windows virtual keys, matching the names accepted by controls.ini.
KEY_VK = {"BACKSPACE": 0x08, "TAB": 0x09, "ENTER": 0x0D, "ESC": 0x1B, "SPACE": 0x20,
          "CAPSLOCK": 0x14, "PGUP": 0x21, "PGDN": 0x22, "END": 0x23, "HOME": 0x24,
          "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28, "INSERT": 0x2D, "DELETE": 0x2E,
          "NUMMUL": 0x6A, "NUMADD": 0x6B, "NUMSUB": 0x6D, "NUMDEC": 0x6E, "NUMDIV": 0x6F,
          "LSHIFT": 0xA0, "RSHIFT": 0xA1, "LCTRL": 0xA2, "RCTRL": 0xA3, "LALT": 0xA4, "RALT": 0xA5,
          "SEMICOLON": 0xBA, "EQUALS": 0xBB, "COMMA": 0xBC, "MINUS": 0xBD, "PERIOD": 0xBE,
          "SLASH": 0xBF, "GRAVE": 0xC0, "LBRACKET": 0xDB, "BACKSLASH": 0xDC, "RBRACKET": 0xDD,
          "APOSTROPHE": 0xDE}
KEY_VK.update({chr(code): code for code in range(ord("A"), ord("Z") + 1)})
KEY_VK.update({str(number): 0x30 + number for number in range(10)})
KEY_VK.update({"NUM%d" % number: 0x60 + number for number in range(10)})
KEY_VK.update({"F%d" % number: 0x6F + number for number in range(1, 25)})
VK_KEY = {code: name for name, code in KEY_VK.items()}
ALIASES = {"SQUARE": "1", "TRIANGLE": "2", "CROSS": "3", "CIRCLE": "4", "LP": "1", "RP": "2", "LK": "3", "RK": "4"}


class Document:
    def __init__(self, text=""):
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.bom = next((bom for bom in ("\ufeff", "\xef\xbb\xbf") if text.startswith(bom)), "")
        text = text[len(self.bom):]
        self.history = None
        lines = text.splitlines(keepends=True)
        if lines and lines[0].startswith("; openrecomp-local-players "):
            try:
                data = json.loads(base64.b64decode(lines[0].split(" ", 2)[2]).decode("utf-8"))
                if (isinstance(data, dict) and all(isinstance(data.get(key), str) for key in ("original", "applied"))
                        and data.get("mode") in (*MODES, "custom")):
                    self.history = data
                    lines.pop(0)
            except (ValueError, UnicodeError, TypeError):
                pass
        self.lines = lines

    def entries(self, section):
        active, seen = False, False
        for index, line in enumerate(self.lines):
            heading = re.match(r"\s*\[([^]]+)\]", line)
            if heading:
                matches = heading[1].strip().lower() == section.lower()
                active = matches and not seen
                seen = seen or matches
            elif active:
                item = re.match(r"\s*([^=;#]+?)\s*=\s*([^;#\r\n]*)", line)
                if item:
                    yield index, item[1].strip(), item[2].strip()

    def get(self, section, key, default=""):
        values = [value for _index, name, value in self.entries(section) if name.lower() == key.lower()]
        return values[-1] if values else default

    def set(self, section, key, value):
        found = [index for index, name, _value in self.entries(section)
                 if (self.target(name) == self.target(key) if section.lower() in ("keys1", "keys2")
                     else name.lower() == key.lower())]
        if found:
            for index in found:
                old = self.lines[index]
                if next((old_value for i, _key, old_value in self.entries(section) if i == index), None) == str(value):
                    continue
                comment = re.search(r"\s+[;#].*", old.rstrip("\r\n"))
                self.lines[index] = f"{key} = {value}" + (comment[0] if comment else "") + self.newline
            return
        start = next((i for i, line in enumerate(self.lines)
                      if re.match(r"\s*\[" + re.escape(section) + r"\]\s*", line, re.I)), None)
        if start is None:
            if self.lines and not self.lines[-1].endswith(("\n", "\r")):
                self.lines[-1] += self.newline
            self.lines.extend([f"[{section}]{self.newline}", f"{key} = {value}{self.newline}"])
        else:
            if not self.lines[start].endswith(("\n", "\r")):
                self.lines[start] += self.newline
            self.lines.insert(start + 1, f"{key} = {value}{self.newline}")

    def keyboard_port(self, kind):
        try:
            return int(self.get("general", "keyboard2" if kind == "keys2" else "keyboard", "2" if kind == "keys2" else "1")) - 1
        except ValueError:
            return -1

    def mode(self):
        sections = [match[1].lower() for line in self.lines if (match := re.match(r"\s*\[([^]]+)\]", line))]
        if any(sections.count(name) > 1 for name in ("general", "port1", "port2", "keys1", "keys2")):
            return "custom"
        if any(self.get("port%d" % port, "device", "auto").lower() != "auto" for port in range(3, 8)):
            return "custom"
        routing = (self.keyboard_port("keys1") + 1, self.keyboard_port("keys2") + 1,
                   self.get("port1", "device", "auto").lower(), self.get("port2", "device", "auto").lower())
        # Read the shipped default, the T5DR editor's spelling, and older OpenRecomp files.
        if routing == (1, 2, "auto", "auto") and not self.has_keys("keys2"):
            return "one"
        if routing == (1, 0, "auto", "none"):
            return "one"
        if routing == (0, 0, "auto", "auto"):
            return "two_controllers"
        if routing == (1, 0, "auto", "auto"):
            minimum = self.get("general", "min_ports", "1")
            return {"1": "one", "2": "two_controllers"}.get(minimum, "custom")
        mode = next((mode for mode, values in MODES.items() if values == routing), "custom")
        if mode == "two_keyboards":
            try:
                sources = [{source for values in self._own_keys(section).values() for source in values}
                           for section in ("keys1", "keys2")]
            except RuntimeError:
                return "custom"
            if not all(sources) or sources[0] & sources[1]:
                return "custom"
        return mode

    def has_keys(self, section):
        return any(value and key.lower() != "preset" for _i, key, value in self.entries(section)) or bool(self.get(section, "preset"))

    @staticmethod
    def target(key):
        parts = [ALIASES.get(part, part) for part in key.upper().split("+")]
        if all(part in ("1", "2", "3", "4") for part in parts):
            parts = sorted(set(parts))
        return "+".join(parts)

    @staticmethod
    def source(source):
        source = source.upper()
        source = SOURCE_ALIASES.get(source, source)
        if re.fullmatch(r"VK_[0-9A-F]+", source):
            code = int(source[3:], 16)
            return VK_KEY.get(code, "VK_%02X" % code)
        return source

    def _own_keys(self, section):
        preset = self.get(section, "preset", "classic" if section == "keys1" else "").lower()
        plans = {"classic": CLASSIC_KEYS, "tekken": KEYSETS[0], "wasd": KEYSETS[0], "numpad": KEYSETS[1]}
        if preset and preset not in plans:
            raise RuntimeError("@controls.unsupported")
        own = {key: value.split() for key, value in plans.get(preset, {}).items()}
        for _i, key, value in self.entries(section):
            if key.lower() in ("preset", "socd", "macros"):
                continue
            target, sources = self.target(key), [self.source(source) for source in value.split()]
            for other in own:
                if other != target:
                    own[other] = [source for source in own[other] if source not in sources]
            own[target] = sources
        return own

    def _stock_keyboard(self, section):
        return section == "keys1" and self.get(section, "preset", "classic").lower() == "classic" and not any(
            key.lower() not in ("preset", "socd", "macros") for _i, key, _value in self.entries(section))

    def render(self):
        return self.bom + "".join(self.lines)

    def serialized(self):
        if self.history is None:
            return self.render()
        marker = base64.b64encode(json.dumps(self.history, ensure_ascii=False).encode("utf-8")).decode("ascii")
        return self.bom + "; openrecomp-local-players " + marker + self.newline + "".join(self.lines)

    def _restored(self):
        """Undo our unchanged generated entries, keeping the player's later file edits."""
        if self.history is None:
            return Document(self.render())
        original, applied = Document(self.history["original"]), Document(self.history["applied"])
        if self.render() == applied.render():
            return original
        restored = Document(self.render())
        sections = {match[1].strip().lower() for line in applied.lines
                    if (match := re.match(r"\s*\[([^]]+)\]", line))}
        for section in sections:
            before = {name.lower(): (index, name, value) for index, name, value in original.entries(section)}
            generated = {name.lower(): (index, name, value) for index, name, value in applied.entries(section)}
            for key, (index, name, value) in generated.items():
                previous = before.get(key)
                if previous is not None and previous[2] == value:
                    continue
                current = [(i, current_value) for i, current_name, current_value in restored.entries(section)
                           if current_name.lower() == key]
                if not current or any(current_value != value for _i, current_value in current):
                    continue
                if previous is not None:
                    if len(current) == 1 and restored.lines[current[0][0]] == applied.lines[index]:
                        restored.lines[current[0][0]] = original.lines[previous[0]]
                    else:
                        restored.set(section, previous[1], previous[2])
                else:
                    for current_index, _current_value in reversed(current):
                        line = restored.lines[current_index]
                        comment = re.search(r"\s+[;#].*", line.rstrip("\r\n"))
                        if comment and line != applied.lines[index]:
                            restored.lines[current_index] = comment[0].lstrip() + restored.newline
                        else:
                            restored.lines.pop(current_index)
            existed = any(re.match(r"\s*\[" + re.escape(section) + r"\]\s*", line, re.I)
                          for line in original.lines)
            if not existed:
                start = next((i for i, line in enumerate(restored.lines)
                              if re.match(r"\s*\[" + re.escape(section) + r"\]\s*", line, re.I)), None)
                if start is not None:
                    end = next((i for i in range(start + 1, len(restored.lines))
                                if re.match(r"\s*\[", restored.lines[i])), len(restored.lines))
                    heading = next(line for line in applied.lines
                                   if re.match(r"\s*\[" + re.escape(section) + r"\]\s*", line, re.I))
                    if restored.lines[start] == heading and not any(line.strip() for line in restored.lines[start + 1:end]):
                        del restored.lines[start:end]
        return restored

    def setup(self, mode):
        if mode not in MODES and mode != "custom":
            raise ValueError("@controls.unsupported")
        original = self._restored()
        base_mode = self.history["mode"] if self.history else self.mode()
        old_route = (original.keyboard_port("keys1") + 1, original.keyboard_port("keys2") + 1,
                     original.get("port1", "device", "auto").lower(), original.get("port2", "device", "auto").lower())
        legacy = ((mode == "one" and old_route == (1, 0, "auto", "none")) or
                  (mode == "two_controllers" and old_route == (0, 0, "auto", "auto")))
        if mode == "custom" or (mode == base_mode and (self.history or self.render()) and not legacy):
            self.lines, self.bom, self.history = original.lines, original.bom, None
            return self.render()
        work = Document(original.render())
        if mode == "two_keyboards":
            work._two_keyboards()
        keyboard, keyboard2, port1, port2 = MODES[mode]
        for section, key, value in (("general", "keyboard", keyboard), ("general", "keyboard2", keyboard2),
                                    ("general", "min_ports", 1 if mode == "one" else 2),
                                    ("port1", "device", port1), ("port2", "device", port2)):
            work.set(section, key, value)
        applied = work.render()
        history = dict(original=original.render(), applied=applied, mode=base_mode)
        self.lines, self.bom, self.history = work.lines, work.bom, history
        return self.serialized()

    def _two_keyboards(self):
        existing = [not self._stock_keyboard(section) and self.has_keys(section) for section in ("keys1", "keys2")]
        own = [self._own_keys(section) if existing[player] else {}
               for player, section in enumerate(("keys1", "keys2"))]
        used = [{source for sources in player.values() for source in sources} for player in own]
        if used[0] & used[1]:
            raise RuntimeError("@controls.keyboard_overlap")
        blocked = used[0] | used[1]
        for player in sorted(range(2), key=lambda p: not existing[p]):
            section = ("keys1", "keys2")[player]
            if existing[player]:
                for target, sources in own[player].items():
                    if not any(self.target(key) == target for _i, key, _value in self.entries(section)):
                        self.set(section, target, " ".join(sources))
                missing = [target for target in KEYSETS[0] if target not in own[player]]
                if missing:
                    plan = generate_keys(blocked, own[player])
                    for target in missing:
                        self.set(section, target, plan[target])
                        blocked.add(plan[target])
                continue
            preferred = KEYSETS[player]
            plan = preferred if not blocked.intersection(preferred.values()) else generate_keys(blocked)
            self.set(section, "preset", "tekken" if player == 0 else "numpad")
            for target, source in plan.items():
                self.set(section, target, source)
            blocked.update(plan.values())

    def keyboard_help(self):
        out = {}
        for player, section in enumerate(("keys1", "keys2"), 1):
            try:
                effective = self._own_keys(section)
            except RuntimeError:
                effective = {}
            for part, targets in (("directions", ("UP", "LEFT", "DOWN", "RIGHT")), ("attacks", ("1", "2", "3", "4"))):
                out[f"p{player}_{part}"] = " ".join(" / ".join(effective.get(target, [])) for target in targets)
        return out


DIRECTION_BLOCKS = (("UP", "DOWN", "LEFT", "RIGHT"), ("W", "S", "A", "D"),
                    ("I", "K", "J", "L"), ("T", "G", "F", "H"), ("NUM8", "NUM5", "NUM4", "NUM6"))
ATTACK_BLOCKS = (("U", "I", "J", "K"), ("G", "H", "B", "N"), ("J", "K", "N", "M"),
                 ("NUM4", "NUM5", "NUM1", "NUM2"), ("T", "Y", "G", "H"), ("E", "R", "D", "F"),
                 ("Q", "W", "A", "S"))


def generate_keys(blocked, existing=None):
    """Whole direction/attack blocks, then nearby ordinary keys; own keys stay on their actions."""
    used, existing, plan = set(blocked), existing or {}, {}
    for targets, blocks in ((("UP", "DOWN", "LEFT", "RIGHT"), DIRECTION_BLOCKS),
                            (("1", "2", "3", "4"), ATTACK_BLOCKS)):
        if all(target in existing for target in targets):
            continue
        ranked = sorted(blocks, key=lambda block: -sum(key in existing.get(target, [])
                                                     for target, key in zip(targets, block)))
        if targets[0] == "UP":
            ranked = [block for block in ranked if all(not existing.get(target) or key in existing[target]
                                                        for target, key in zip(targets, block))]
        block = next((block for block in ranked if all(key not in used or key in existing.get(target, [])
                                                       for target, key in zip(targets, block))), None)
        if block is None:
            raise RuntimeError("@controls.keyboard_overlap")
        for target, key in zip(targets, block):
            if target not in existing:
                plan[target] = key
                used.add(key)
    spare = iter(list("OPLQWERTYUIASDFGHJKZXCVBNM") + ["SEMICOLON", "APOSTROPHE", "LBRACKET", "RBRACKET",
                 "COMMA", "PERIOD", "SLASH", "BACKSLASH", "MINUS", "EQUALS", "ENTER", "BACKSPACE", "TAB", "SPACE"] +
                 ["NUM%d" % n for n in range(10)] + ["NUMADD", "NUMSUB", "NUMMUL", "NUMDIV", "NUMDEC"] +
                 ["F%d" % n for n in (5, 6, 7, 8, 9, 12)])
    for target in ("1+2", "3+4", "L1", "R1", "L2", "R2", "START", "SELECT"):
        if target in existing:
            continue
        source = next((key for key in spare if key not in used), None)
        if source is None:
            raise RuntimeError("@controls.keyboard_overlap")
        plan[target] = source
        used.add(source)
    return plan
