"""One switch for everything the offline game can unlock (T5DR page): with a T5DR that has the switch itself and with one that has not."""
import types
import unittest

from openrecomp.adapters import t5dr

ROWS = ("unlock_all", "unlock_stages", "unlock_jinpachi", "unlock_items")


class Saved(dict):
    saves = 0

    def save(self):
        self.saves += 1


def page(defaults, **saved):
    a = t5dr.T5DR.__new__(t5dr.T5DR)
    a.core = types.SimpleNamespace(DEFAULTS=dict(defaults))
    a.s = Saved({**defaults, **saved})
    return a


OLD = dict(unlock_stages=False, unlock_items=False, unlock_jinpachi=False)      # T5DR 1.2.9
NEW = dict(OLD, unlock_all=True)


def rows(a):
    return {r["id"]: r["value"] for r in a._unlock_settings()}


class UnlockAll(unittest.TestCase):
    def test_new_game_everything_is_on_and_one_row_is_enough(self):
        a = page(NEW)
        self.assertEqual(rows(a), {"unlock_all": True})
        a.set_setting("unlock_all", False)
        self.assertEqual((a.s["unlock_all"], a.s.saves), (False, 1))
        self.assertEqual(rows(a), dict.fromkeys(ROWS, False))
        a.set_setting("unlock_jinpachi", True)
        self.assertEqual(rows(a), dict(dict.fromkeys(ROWS, False), unlock_jinpachi=True))

    def test_new_game_keeps_the_single_choices(self):
        a = page(NEW, unlock_all=False, unlock_items=True)
        a.set_setting("unlock_all", True)
        a.set_setting("unlock_all", False)
        self.assertEqual((a.s["unlock_stages"], a.s["unlock_items"]), (False, True))

    def test_old_game_the_switch_stands_for_the_three(self):
        a = page(OLD)
        self.assertEqual(rows(a), dict.fromkeys(ROWS, False))
        a.set_setting("unlock_all", True)
        self.assertEqual({k: a.s[k] for k in OLD}, dict.fromkeys(OLD, True))
        self.assertNotIn("unlock_all", a.s)         # the old launcher does not know the name
        self.assertEqual(rows(a), {"unlock_all": True})

    def test_a_game_without_jinpachis_switch(self):
        a = page(dict(unlock_stages=False, unlock_items=False))
        self.assertEqual(list(rows(a)), ["unlock_all", "unlock_stages", "unlock_items"])


if __name__ == "__main__":
    unittest.main()
