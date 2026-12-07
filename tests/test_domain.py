import unittest
from datetime import date, datetime

from spades import voices
from spades.brief import Brief, BriefStore, slugify
from spades.phone import is_e164, to_e164
from spades.reports import CallReport, ReportStore, report_label

from .fakes import READY_BRIEF, make_project


class PhoneTests(unittest.TestCase):
    def test_parses_common_formats(self):
        for text in ("585 555 0123", "(585) 555-0123", "+1 585.555.0123", "15855550123", "call 585-555-0123"):
            self.assertEqual(to_e164(text), "+15855550123", text)

    def test_rejects_non_numbers(self):
        self.assertIsNone(to_e164("no number here"))
        self.assertIsNone(to_e164(None))
        self.assertFalse(is_e164("5855550123"))
        self.assertTrue(is_e164("+15855550123"))


class BriefTests(unittest.TestCase):
    def test_blanks_and_warnings(self):
        b = Brief("x [[FILL: name]] y [[FILL: name]] [[FILL: date]]")
        self.assertEqual(b.blanks, ["[[FILL: date]]", "[[FILL: name]]"])
        self.assertEqual(len(b.warnings), 1)
        self.assertEqual(Brief(READY_BRIEF).warnings, [])

    def test_handoff_line(self):
        self.assertFalse(Brief(READY_BRIEF).allows_handoff)
        on = Brief(READY_BRIEF).with_handoff(True)
        self.assertTrue(on.allows_handoff)
        self.assertFalse(on.with_handoff(False).allows_handoff)

    def test_handoff_section_added_before_ending(self):
        b = Brief("# Brief\n## When to end the call\n- done\n").with_handoff(True)
        self.assertLess(b.text.index("## Handoff"), b.text.index("## When to end the call"))
        self.assertIn("Bring the account holder in", b.text)

    def test_store_names(self):
        store = BriefStore(make_project() / "briefs")
        path = store.new_path("Walmart: Missing Camera!", date(2026, 12, 6))
        self.assertEqual(path.name, "2026-12-06_walmart-missing-camera.md")
        store.save(path, Brief.of("hello\n\n"))
        self.assertEqual(store.load(path).text, "hello\n")
        self.assertEqual(slugify(""), "call")


class ReportTests(unittest.TestCase):
    CALL = {"startedAt": "a", "endedAt": "b", "endedReason": "customer-ended-call", "cost": 1.5,
            "analysis": {"summary": "Done.", "structuredData": {"reached_human": True}},
            "artifact": {"transcript": "AI: hi", "recordingUrl": "https://rec"}}

    def test_fields(self):
        r = CallReport(self.CALL)
        self.assertEqual((r.summary, r.transcript, r.recording_url, r.cost), ("Done.", "AI: hi", "https://rec", 1.5))
        self.assertFalse(r.handed_off)
        self.assertTrue(CallReport({"endedReason": "assistant-forwarded-call"}).handed_off)

    def test_save_strips_date_and_writes_both_files(self):
        folder = make_project() / "call_reports"
        md = ReportStore(folder).save(self.CALL, report_label("2026-12-06_my.call", test=True),
                                      datetime(2026, 12, 6, 15, 11))
        self.assertEqual(md.name, "2026-12-06_1511_my.call_TEST.md")
        self.assertTrue((folder / "2026-12-06_1511_my.call_TEST.json").exists())
        self.assertIn("# Call report: my.call_TEST", md.read_text(encoding="utf-8"))


class VoiceTests(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(len(voices.ALL_VOICES), 30)
        self.assertEqual(voices.get("Elliot").vapi_config(), {"provider": "vapi", "voiceId": "Elliot", "version": 2})
        self.assertEqual(voices.get("Leo").vapi_config(), {"provider": "vapi", "voiceId": "Leo"})
        self.assertTrue(voices.get("cartesia:Leo").emotive)

    def test_raw_voice(self):
        v = voices.resolve("11labs", "abc")
        self.assertEqual(v.vapi_config(), {"provider": "11labs", "voiceId": "abc"})
        self.assertFalse(v.emotive)


if __name__ == "__main__":
    unittest.main()
