"""0.1.9: the Play by IP texts (direct.*) in all seven catalogs.

Every status and reason key of the Play by IP protocol (T5DR Online 1.2.5, PLAYBYIP_PROTOCOL.md section 6) has one
catalog key direct.s.<key> with exactly the protocol's placeholders, in every language. The table below is that
section, pinned. With OPENRECOMP_TEST_PLAYBYIP_PROTOCOL=<path of PLAYBYIP_PROTOCOL.md> the test also reads the
document itself and compares keys, placeholders and the English sentences with it.
"""
import json
import os
import re
import unittest
from pathlib import Path

from openrecomp import i18n

ROOT = Path(__file__).parents[1]

# key -> placeholders (PLAYBYIP_PROTOCOL.md section 6)
PROTOCOL = {
    "host_wait": set(), "host_candidate": {"name"}, "join_connecting": set(), "opening": {"name"},
    "measuring": {"name"}, "starting": {"name", "ms", "delay"}, "playing": {"name"}, "playing_nolink": {"name"},
    "result_wait": set(), "result_won": {"mine", "theirs", "name"}, "result_lost": {"mine", "theirs", "name"},
    "result_draw": {"name"}, "result_void": {"name"}, "result_void_conn": {"name"}, "result_quit_them": {"name"},
    "result_quit_me": set(), "again_wait": {"name"}, "again_offer": {"name"}, "stopped": set(),
    "host_timeout": set(), "left_me": set(), "left": {"name"}, "closed": {"name"}, "lost": set(), "timeout": set(),
    "restart": set(), "unreachable": {"port"}, "no_answer": set(), "version": set(), "build": set(), "busy": set(),
    "later": set(), "udp": {"port"}, "udp_host": {"name", "port"}, "bad_setup": set(), "protocol": set(),
    "bad_address": set(), "ipv6": set(), "port_tcp_busy": {"port"}, "port_udp_busy": {"port"},
    "game_failed": set(), "ports_working": set(), "ports_open": {"address"}, "ports_open_noaddr": set(),
    "ports_partial": {"tcp", "udp", "lan"}, "ports_none": {"tcp", "udp", "lan"}, "ports_off": {"tcp", "udp", "lan"},
    "ports_shared": set(), "lan": {"lan"}, "firewall": {"program"},
}
# The T5DR window's own extra lines the session needs too (tk_direct.py): no score, no ping, no LAN address,
# idle, ended, an unknown key.
EXTRA = {
    "idle": set(), "ended": set(), "unknown": set(), "starting_noping": {"name"}, "result_won_noscore": {"name"},
    "result_lost_noscore": {"name"}, "ports_partial_nolan": {"tcp", "udp"}, "ports_none_nolan": {"tcp", "udp"},
    "ports_off_nolan": {"tcp", "udp"},
}
PAGE = (
    "direct.title", "direct.hint", "direct.host", "direct.host_hint", "direct.join", "direct.join_hint",
    "direct.again", "direct.leave", "direct.stop_hosting", "direct.address", "direct.address_hint", "direct.back",
    "direct.lobby", "direct.lobby_hint", "direct.role_host", "direct.role_join", "direct.row.role",
    "direct.row.address", "direct.row.lan", "direct.row.port", "direct.row.ports", "direct.row.firewall",
    "direct.row.opponent", "direct.row.ping", "direct.row.delay", "direct.row.result", "direct.row.score",
    "direct.game_running", "direct.not_built", "direct.bad_setup_env",
)
# Words that are the same in some languages ("Ping", "Port", "Host", "Firewall", French "Score").
SAME_ALLOWED = {"direct.row.ping", "direct.row.port", "direct.role_host", "direct.row.firewall", "direct.row.score"}


def catalogs():
    return {code: json.loads((ROOT / "openrecomp" / "i18n" / (code + ".json")).read_text(encoding="utf-8"))
            for code in i18n.LANGUAGES}


def placeholders(text):
    return set(re.findall(r"{(.*?)}", text))


def protocol_section6(path):
    """{key: English sentence} from the protocol document's section 6 table."""
    text = Path(path).read_text(encoding="utf-8")
    body = text.split("## 6.", 1)[1].split("\n## ", 1)[0]
    out = {}
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 2 or cells[0] in ("key", "") or set(cells[0]) <= set("-"):
            continue
        name, sentence = cells
        if name.startswith("ports:"):
            keys = ["ports_" + k.strip() for k in name[len("ports:"):].split("/")]
        elif name.endswith(" line"):
            keys = [name[:-len(" line")]]
        else:
            keys = [k.strip() for k in re.split(r"[/,]", name)]
        parts = [p.strip() for p in sentence.split(" / ")]
        for n, key in enumerate(keys):
            out[key] = parts[n] if len(parts) == len(keys) else sentence
    return out


class DirectCatalogs(unittest.TestCase):
    def setUp(self):
        self.catalogs = catalogs()
        self.english = self.catalogs["en"]

    def test_every_protocol_key_has_its_text_with_exactly_its_placeholders(self):
        for key, names in {**PROTOCOL, **EXTRA}.items():
            for code, entries in self.catalogs.items():
                with self.subTest(key=key, language=code):
                    text = entries.get("direct.s." + key)
                    self.assertTrue(text and text.strip())
                    self.assertEqual(placeholders(text), names)
                    text.format(**{name: "1" for name in names})       # no stray brace

    def test_the_page_texts_and_refusals_exist_and_are_translated(self):
        for key in PAGE:
            for code, entries in self.catalogs.items():
                with self.subTest(key=key, language=code):
                    self.assertTrue((entries.get(key) or "").strip())
                    self.assertEqual(placeholders(entries[key]), set())
                    if code != "en" and key not in SAME_ALLOWED:
                        self.assertNotEqual(entries[key], self.english[key])

    def test_seven_catalogs_have_the_same_direct_keys_and_placeholders(self):
        keys = {k for k in self.english if k.startswith("direct.")}
        self.assertTrue({"direct.s." + k for k in PROTOCOL} | set(PAGE) <= keys)
        for code, entries in self.catalogs.items():
            with self.subTest(language=code):
                self.assertEqual({k for k in entries if k.startswith("direct.")}, keys)
                for key in keys:
                    self.assertEqual(placeholders(entries[key]), placeholders(self.english[key]), key)

    def test_sentences_are_translated(self):
        # Only shared words and the T5DR product name may stay in English; every sentence is translated.
        for key in (k for k in self.english if k.startswith("direct.s.")):
            for code, entries in self.catalogs.items():
                if code != "en":
                    with self.subTest(key=key, language=code):
                        self.assertNotEqual(entries[key], self.english[key])

    def test_the_english_sentences_are_the_protocols(self):
        # pinned: a few sentences word for word (the full comparison runs against the document, below)
        self.assertEqual(self.english["direct.s.host_wait"], "Waiting for your friend. Tell them your address.")
        self.assertEqual(self.english["direct.s.starting"],
                         "Starting the match against {name}: ping {ms} ms, input delay {delay} frames.")
        self.assertEqual(self.english["direct.s.bad_setup"], self.english["direct.s.protocol"])
        self.assertEqual(self.english["direct.s.ports_partial"], self.english["direct.s.ports_none"])

    @unittest.skipUnless(os.environ.get("OPENRECOMP_TEST_PLAYBYIP_PROTOCOL"), "set OPENRECOMP_TEST_PLAYBYIP_PROTOCOL")
    def test_against_the_protocol_document(self):
        table = protocol_section6(os.environ["OPENRECOMP_TEST_PLAYBYIP_PROTOCOL"])
        self.assertEqual(set(table), set(PROTOCOL))
        for key, sentence in table.items():
            with self.subTest(key=key):
                self.assertEqual(placeholders(sentence), PROTOCOL[key])
                self.assertEqual(self.english["direct.s." + key], sentence)


if __name__ == "__main__":
    unittest.main()
