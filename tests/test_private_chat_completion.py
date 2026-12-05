"""A sent private message comes back to the sender through the adapter's own completion path (fakes only).

Tekken 4 0.1.8 passed only the challenges' replies on to the lobby feature modules, so the server's reply to a
private message was dropped: the other player got the message, the sender's thread stayed empty and the text stayed
in the input box. These tests go through online_action / online_poll of both adapters, not the feature module alone.
"""
import os
import tempfile
import unittest
from unittest import mock

from openrecomp.adapters import t4_online, t5_features
from test_online_adapter import Subject as T5Subject
from test_t4_online import Subject as T4Subject


def envelope(mid, sender, recipient, text):
    return dict(id=mid, **{"from": dict(id=sender.lower(), name=sender, guest=True)},
                to=dict(id=recipient.lower(), name=recipient, guest=True), text=text, time=100.0,
                receipt="signed-receipt-" + mid)


def private_client(client, fail=None):
    """What a logged-in lobby client offers for private chat; the reply is the server's accepted envelope."""
    client.me = dict(id="fakeplayer", name="FakePlayer")
    client.players = [dict(id="peer-id", name="Peer"), dict(id="fakeplayer", name="FakePlayer")]
    client.private_chat_ok = lambda: True
    client.is_muted = lambda name: False
    client.sent = []

    def private_message(name, text):
        client.sent.append((name, text))
        if fail:
            raise fail
        return dict(t="private_sent", message=envelope("pm%d" % len(client.sent), "FakePlayer", name, text))
    client.private_message = private_message
    return client


class T5LobbySubject(T5Subject):
    online_lobby = True


class Flow:
    """The same checks for every adapter with a lobby."""

    def login(self, fail=None):
        self.a.set_text_value("online_name", "FakePlayer")
        self.a.online_action("login_guest")
        self.a.online_poll()
        self.assertEqual(self.a.online_state()["phase"], "logged_in")
        return private_client(self.a.clients[-1], fail)

    def chat(self):
        return self.a.online_state()["private_chat"]

    def write(self, text):
        self.a.online_action("private_open:peer-id")
        self.assertEqual(self.chat()["selected"], "peer")
        self.a.set_text_value("online_private_chat", text)
        self.a.online_action("private_send")

    def test_own_message_reaches_the_senders_thread_and_the_input_is_cleared(self):
        client = self.login()
        self.write("good games")
        self.assertEqual(client.sent, [("Peer", "good games")])
        self.a.online_poll()
        thread = self.chat()["threads"][0]
        self.assertEqual([(line["name"], line["text"]) for line in thread["messages"]],
                         [("FakePlayer", "good games")])
        self.assertEqual(self.a.text_value("online_private_chat"), "")
        self.assertEqual(self.chat()["unread"], 0)
        self.assertEqual(self.a.online_state()["message"], "@online_chat.private_sent")
        self.assertFalse(self.a.online_state()["busy"])

    def test_second_message_and_the_answer_share_the_thread(self):
        client = self.login()
        self.write("one")
        self.a.online_poll()
        self.a.set_text_value("online_private_chat", "two")
        self.a.online_action("private_send")
        self.a.online_poll()
        client.events.put(dict(envelope("pm9", "Peer", "FakePlayer", "three"), t="private_message"))
        self.a.online_poll()
        thread = self.chat()["threads"][0]
        self.assertEqual([(line["name"], line["text"]) for line in thread["messages"]],
                         [("FakePlayer", "one"), ("FakePlayer", "two"), ("Peer", "three")])
        self.assertEqual(self.a.text_value("online_private_chat"), "")

    def test_refused_message_keeps_the_text_and_says_why(self):
        error = RuntimeError("refused")
        error.code = "rate_limited"
        self.login(error)
        self.write("too fast")
        self.a.online_poll()
        self.assertEqual(self.chat()["threads"][0]["messages"], [])
        self.assertEqual(self.a.text_value("online_private_chat"), "too fast")
        state = self.a.online_state()
        self.assertEqual(state["phase"], "logged_in")
        self.assertNotIn(state["message"], ("", "@online_chat.private_sent", "@online.logged_in"))


class T4PrivateChatCompletionTests(Flow, unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=os.getcwd())
        self.addCleanup(self.directory.cleanup)
        self.enterContext(mock.patch.dict(os.environ, OPENRECOMP_HOME=self.directory.name))
        self.enterContext(mock.patch("openrecomp.adapters.t4_online.game_process_running", return_value=False))
        self.a = T4Subject(self.directory.name)
        self.addCleanup(self.a.online_close)

    def test_every_lobby_feature_reply_reaches_its_module(self):
        """No T4 lobby feature's reply is dropped: each prefix a T4 feature module submits is passed on."""
        self.login()
        prefixes = set()
        for module in t5_features.modules(self.a):
            prefix = getattr(module, "PREFIX", None)
            if prefix is None:
                with open(module.__file__, encoding="utf-8") as stream:
                    source = stream.read()
                prefix = next(name for name in ("feature_accounts:", "feature_tour:") if name in source)
            prefixes.add(prefix)
        self.assertEqual(len(prefixes), len(t4_online.T4_FEATURE_MODULES))
        self.assertIn("feature_private:", prefixes)
        for prefix in sorted(prefixes):
            with mock.patch.object(t5_features, "completion", return_value=True) as passed:
                self.assertTrue(self.a._online_completion(prefix + "unknown-verb", None, None), prefix)
            passed.assert_called_once_with(self.a, prefix + "unknown-verb", None, None)


class T5PrivateChatCompletionTests(Flow, unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=os.getcwd())
        self.addCleanup(self.directory.cleanup)
        self.enterContext(mock.patch.dict(os.environ, OPENRECOMP_HOME=self.directory.name))
        self.a = T5LobbySubject(self.directory.name)
        self.addCleanup(self.a.online_close)

    def test_every_lobby_feature_reply_reaches_its_module(self):
        self.login()
        self.assertEqual(tuple(t5_features._names(self.a)), t5_features.MODULES)
        with mock.patch.object(t5_features, "completion", return_value=True) as passed:
            self.assertTrue(self.a._online_completion("feature_private:send", None, None))
        passed.assert_called_once_with(self.a, "feature_private:send", None, None)


if __name__ == "__main__":
    unittest.main()
