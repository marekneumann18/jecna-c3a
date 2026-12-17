"""Testy pro supl_service.check_and_notify_changes.

Hlídá hlavní pravidlo: na jeden den a třídu se pošlou maximálně 2 zprávy
(jednou předběžný rozvrh „v přípravě“, jednou finální rozvrh).

Spuštění:
    python3 -m unittest test_supl_service -v
"""

import json
import os
import tempfile
import unittest
from unittest import mock

import supl_service as s

DAY = "2030-01-07"  # pondělí v budoucnosti, ať ho parse nesfiltruje


def make_payload(in_work, with_changes=True, text="1/2 A 5b (lr) odpadá"):
    if with_changes:
        cell = {"text": text, "backgroundColor": "#f00", "foregroundColor": "#fff"}
        changes = {"C3a": [cell] + [None] * 9}
    else:
        changes = {"C3a": [None] * 10}
    return {
        "status": {"lastUpdated": "10:00"},
        "announcements": {},
        "schedule": {
            DAY: {
                "info": {"inWork": in_work},
                "changes": changes,
                "absence": [],
                "takesPlace": "",
                "reservedRooms": [],
            }
        },
    }


class NotifyDedupeTest(unittest.TestCase):
    def setUp(self):
        tmpdir = tempfile.mkdtemp()
        self.state_file = os.path.join(tmpdir, "supl_state.json")
        patcher = mock.patch.object(s, "STATE_FILE", self.state_file)
        patcher.start()
        self.addCleanup(patcher.stop)

        os.environ["DISCORD_WEBHOOK_URL"] = "https://example.invalid/webhook"
        self.sent = []

        def fake_send(url, payload):
            self.sent.append(payload["embeds"][0].get("title", ""))
            return True, "ok"

        send_patcher = mock.patch.object(s, "send_discord_webhook", side_effect=fake_send)
        send_patcher.start()
        self.addCleanup(send_patcher.stop)

    def run_check(self, in_work, with_changes=True, text="1/2 A 5b (lr) odpadá"):
        with mock.patch.object(s, "fetch_raw_api_data", return_value=make_payload(in_work, with_changes, text)):
            return s.check_and_notify_changes()

    def read_state(self):
        with open(self.state_file, "r", encoding="utf-8") as f:
            return json.load(f)["days"]

    def sent_phases(self):
        return self.read_state()[DAY]["sent"]

    def test_two_messages_per_day(self):
        # 1) příprava se změnami -> 1 zpráva
        self.assertEqual(self.run_check(in_work=True)["sent_count"], 1)
        self.assertEqual(self.sent_phases(), ["in_work"])

        # 2) další kontroly v přípravě (i s upraveným obsahem) -> nic
        self.assertEqual(self.run_check(in_work=True)["sent_count"], 0)
        self.assertEqual(self.run_check(in_work=True, with_changes=True)["sent_count"], 0)

        # 3) přechod na finální rozvrh -> 1 zpráva
        self.assertEqual(self.run_check(in_work=False)["sent_count"], 1)
        self.assertEqual(self.sent_phases(), ["final", "in_work"])

        # 4) další kontroly finálního rozvrhu -> nic
        self.assertEqual(self.run_check(in_work=False)["sent_count"], 0)
        self.assertEqual(len(self.sent), 2)

    def test_final_schedule_change_is_notified_once(self):
        self.assertEqual(self.run_check(in_work=False)["sent_count"], 1)

        # stejný obsah -> nic
        self.assertEqual(self.run_check(in_work=False)["sent_count"], 0)

        # škola upraví finální rozvrh -> 1 aktualizace
        self.assertEqual(self.run_check(in_work=False, text="1/2 C 5b (lr) odpadá")["sent_count"], 1)
        self.assertTrue(self.sent[-1].startswith("🔄 "))

        # a dál už zase nic
        self.assertEqual(self.run_check(in_work=False, text="1/2 C 5b (lr) odpadá")["sent_count"], 0)
        self.assertEqual(len(self.sent), 2)

    def test_final_change_to_no_changes_is_notified(self):
        self.assertEqual(self.run_check(in_work=False)["sent_count"], 1)
        self.assertEqual(self.run_check(in_work=False, with_changes=False)["sent_count"], 1)
        self.assertTrue(self.sent[-1].startswith("🔄 "))

    def test_final_update_can_be_disabled(self):
        cfg = {
            "target_class": "C3a",
            "discord_webhook_url": "https://example.invalid/webhook",
            "notify_on_in_work": True,
            "notify_on_final_update": False,
        }
        with mock.patch.object(s, "load_config", return_value=cfg):
            self.assertEqual(self.run_check(in_work=False)["sent_count"], 1)
            self.assertEqual(self.run_check(in_work=False, text="1/2 C 5b (lr) odpadá")["sent_count"], 0)
        self.assertEqual(len(self.sent), 1)

    def test_final_hash_is_stored(self):
        text = "1/2 A 5b (lr) odpadá"
        self.assertEqual(self.run_check(in_work=False, text=text)["sent_count"], 1)
        self.assertIn("final_hash", self.read_state()[DAY])

    def test_no_message_without_changes_for_class(self):
        self.assertEqual(self.run_check(in_work=True, with_changes=False)["sent_count"], 0)
        self.assertEqual(self.run_check(in_work=False, with_changes=False)["sent_count"], 0)
        self.assertEqual(self.sent, [])

    def test_final_only_when_in_work_notifications_disabled(self):
        with mock.patch.object(s, "load_config", return_value={
            "target_class": "C3a",
            "discord_webhook_url": "https://example.invalid/webhook",
            "notify_on_in_work": False,
        }):
            self.assertEqual(self.run_check(in_work=True)["sent_count"], 0)
            self.assertEqual(self.run_check(in_work=False)["sent_count"], 1)
        self.assertEqual(len(self.sent), 1)

    def test_dry_run_sends_nothing_and_keeps_state(self):
        with mock.patch.object(s, "fetch_raw_api_data", return_value=make_payload(False)):
            res = s.check_and_notify_changes(dry_run=True)
        self.assertEqual(res["sent_count"], 0)
        self.assertEqual(self.sent, [])
        self.assertFalse(os.path.exists(self.state_file))

    def test_failed_send_is_retried(self):
        with mock.patch.object(s, "send_discord_webhook", return_value=(False, "boom")):
            self.assertEqual(self.run_check(in_work=False)["sent_count"], 0)
        self.assertEqual(self.read_state().get(DAY, []), [])
        # po opravě se zpráva pošle (stav se neuložil při chybě)
        self.assertEqual(self.run_check(in_work=False)["sent_count"], 1)


if __name__ == "__main__":
    unittest.main()
