"""Offline test of `tools/vimar.py webhook-ids` (random suffix for the two webhooks, in step across files).

    python3 -m unittest tests.test_webhook_ids -v
"""
import importlib.util
import pathlib
import shutil
import tempfile
import unittest

TOP = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("vimar", TOP / "tools" / "vimar.py")
vimar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vimar)

PKG = (TOP / "home-assistant/vimar_doorbell.yaml").read_text()
GO = (TOP / "home-assistant/go2rtc.example.yaml").read_text()
tokens = iter("%032x" % i for i in range(1, 100))


def fake():
    return next(tokens)


class WebhookIds(unittest.TestCase):
    def test_the_shipped_files_contain_both_names_the_expected_number_of_times(self):
        self.assertEqual(PKG.count("webhook_id: vimar_k40955_swipe"), 1)
        self.assertEqual(PKG.count("webhook_id: vimar_k40955_log"), 1)
        self.assertEqual(GO.count("/api/webhook/vimar_k40955_swipe "), 1)
        self.assertEqual(GO.count("/api/webhook/vimar_k40955_log "), 1)

    def test_both_files_get_the_same_suffix_per_webhook(self):
        new, suffix = vimar.apply_webhook_ids({"pkg": PKG, "go": GO}, token=fake)
        s1, s2 = suffix["vimar_k40955_swipe"], suffix["vimar_k40955_log"]
        self.assertNotEqual(s1, s2)
        self.assertIn("webhook_id: vimar_k40955_swipe_%s\n" % s1, new["pkg"])
        self.assertIn("webhook_id: vimar_k40955_log_%s\n" % s2, new["pkg"])
        self.assertIn("/api/webhook/vimar_k40955_swipe_%s " % s1, new["go"])
        self.assertIn("/api/webhook/vimar_k40955_log_%s " % s2, new["go"])

    def test_nothing_else_changes(self):
        new, suffix = vimar.apply_webhook_ids({"pkg": PKG}, token=fake)
        back = new["pkg"].replace("_" + suffix["vimar_k40955_swipe"], "").replace("_" + suffix["vimar_k40955_log"], "")
        self.assertEqual(back, PKG)

    def test_running_it_again_changes_nothing(self):
        new, _ = vimar.apply_webhook_ids({"pkg": PKG, "go": GO}, token=fake)
        again, _ = vimar.apply_webhook_ids(new, token=fake)
        self.assertEqual(again, new)

    def test_a_new_file_joins_the_existing_suffix(self):
        first, suffix = vimar.apply_webhook_ids({"pkg": PKG}, token=fake)
        both, suffix2 = vimar.apply_webhook_ids({"pkg": first["pkg"], "go": GO}, token=fake)
        self.assertEqual(suffix, suffix2)
        self.assertIn("vimar_k40955_swipe_%s " % suffix["vimar_k40955_swipe"], both["go"])

    def test_rotate_replaces_the_suffix_everywhere(self):
        first, suffix = vimar.apply_webhook_ids({"pkg": PKG, "go": GO}, token=fake)
        rot, suffix2 = vimar.apply_webhook_ids(first, rotate=True, token=fake)
        self.assertNotEqual(suffix, suffix2)
        for text in rot.values():
            for old in suffix.values():
                self.assertNotIn(old, text)

    def test_files_that_disagree_are_refused(self):
        a, _ = vimar.apply_webhook_ids({"pkg": PKG}, token=fake)
        b, _ = vimar.apply_webhook_ids({"go": GO}, token=fake)
        with self.assertRaises(ValueError):
            vimar.apply_webhook_ids({"pkg": a["pkg"], "go": b["go"]})

    def test_similar_names_are_left_alone(self):
        text = "a: vimar_k40955_log_level\nb: input_select.vimar_k40955_swipe_x\nc: vimar_k40955_swipe\n"
        new, suffix = vimar.apply_webhook_ids({"t": text}, token=fake)
        self.assertEqual(new["t"].splitlines()[0], "a: vimar_k40955_log_level")
        self.assertEqual(new["t"].splitlines()[1], "b: input_select.vimar_k40955_swipe_x")
        self.assertEqual(new["t"].splitlines()[2], "c: vimar_k40955_swipe_" + suffix["vimar_k40955_swipe"])

    def test_the_real_random_suffix_is_long_and_unique(self):
        _, s1 = vimar.apply_webhook_ids({"pkg": PKG})
        _, s2 = vimar.apply_webhook_ids({"pkg": PKG})
        for v in s1.values():
            self.assertRegex(v, r"^[0-9a-f]{32}$")
        self.assertNotEqual(s1, s2)

    def test_command_edits_files_in_place_and_keeps_their_mode(self):
        import os
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        pkg, go = tmp / "pkg.yaml", tmp / "go2rtc.yaml"
        pkg.write_text(PKG)
        go.write_text(GO)
        os.chmod(pkg, 0o640)
        ns = type("A", (), {"files": [str(pkg), str(go)], "rotate": False})
        vimar.cmd_webhook_ids(ns)
        self.assertNotIn("webhook_id: vimar_k40955_swipe\n", pkg.read_text())
        self.assertEqual(os.stat(pkg).st_mode & 0o777, 0o640)
        self.assertFalse(list(tmp.glob("*.new")))


if __name__ == "__main__":
    unittest.main()
