"""Offline test of the recovery flow: tools/vimar.py serve (staging + HTTP handler) and on-device/ssh/ram-ssh.sh.

ram-ssh.sh is run here, on this PC, in a temp folder, with a fake dropbearmulti. The copy that runs is changed in
three ways only: the "is /tmp a RAM disk" check is skipped, the work folder is a temp folder, and it stops before
step 3 (device nodes, starting the server) because those touch /dev and must never run on a PC. The part under test,
the checksum check of everything downloaded, runs unchanged.

    python3 -m unittest tests.test_recovery_flow -v      (needs sh and wget)
"""
import http.server
import importlib.util
import pathlib
import shutil
import subprocess
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request

TOP = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("vimar", TOP / "tools" / "vimar.py")
vimar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vimar)

FAKE_MULTI = """#!/bin/sh
# stands in for dropbearmulti: "dropbearkey -t ed25519 -f F" and "dropbearkey -y -f F"
case "$0 $*" in
*"-t ed25519 -f "*) for last; do :; done; echo key > "$last" ;;
*"-y -f "*) echo "Public key portion is:"; echo "ssh-ed25519 AAAAFAKE"; echo "Fingerprint: SHA256:testfingerprint" ;;
esac
"""
PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFAKEKEYFORTESTS test@example"


@unittest.skipUnless(shutil.which("sh") and shutil.which("wget"), "needs sh and wget")
class RecoveryFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stage = self.tmp / "stage"
        self.stage.mkdir()
        multi = self.tmp / "dropbearmulti"
        multi.write_text(FAKE_MULTI)
        self.sha, self.md5 = vimar.stage_recovery_files(self.stage, multi, PUB, TOP / "on-device" / "ssh")

    def serve(self, allowed_client=None):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), vimar.make_serve_handler(self.stage, allowed_client))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1]

    def run_script(self, port, text=None, edit=lambda s: s):
        """Run (a test copy of) the staged ram-ssh.sh. Returns (exit code, output, work folder)."""
        work = self.tmp / "work"
        shutil.rmtree(work, ignore_errors=True)
        text = text if text is not None else (self.stage / "ram-ssh.sh").read_text()
        text = text.replace("grep -q ' /tmp tmpfs ' /proc/mounts", "true").replace("D=/tmp/ssh", "D=%s" % work)
        text = text[:text.index('echo "3/4 creating')]
        text = edit(text)
        script = self.tmp / "r.sh"
        script.write_text(text)
        r = subprocess.run(["sh", str(script), "127.0.0.1", str(port)], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr, work

    # ------------------------------------------------------------------------------------ staging
    def test_staged_script_carries_the_checksums_and_its_own_hash_matches(self):
        text = (self.stage / "ram-ssh.sh").read_text()
        self.assertNotIn("@SUMS_SHA256@", text)
        self.assertNotIn("@SUMS_MD5@", text)
        for name in ("dropbearmulti", "authorized_keys", "start.sh", "make-permanent.sh"):
            self.assertIn(vimar.sha256_file(self.stage / name) + "  " + name, text)
        self.assertEqual(self.sha, vimar.sha256_file(self.stage / "ram-ssh.sh"))
        import hashlib
        self.assertEqual(self.md5, hashlib.md5((self.stage / "ram-ssh.sh").read_bytes()).hexdigest())

    def test_the_repo_copy_has_exactly_one_placeholder_of_each_kind(self):
        text = (TOP / "on-device/ssh/ram-ssh.sh").read_text()
        self.assertEqual(text.count("@SUMS_SHA256@"), 1)
        self.assertEqual(text.count("@SUMS_MD5@"), 1)

    # ------------------------------------------------------------------------------ ram-ssh.sh
    def test_untouched_files_pass_and_the_fingerprint_is_shown(self):
        port = self.serve()
        rc, out, work = self.run_script(port)
        self.assertEqual(rc, 0, out)
        self.assertIn("all files match their checksums (sha256sum)", out)
        self.assertIn("Fingerprint: SHA256:testfingerprint", out)
        self.assertTrue((work / "dropbear_ed25519_host_key").exists())

    def test_a_replaced_file_is_refused_before_anything_runs(self):
        port = self.serve()
        for name in ("dropbearmulti", "authorized_keys", "start.sh", "make-permanent.sh"):
            with self.subTest(file=name):
                good = (self.stage / name).read_bytes()
                (self.stage / name).write_bytes(good + b"\n# evil\n")
                try:
                    rc, out, work = self.run_script(port)
                finally:
                    (self.stage / name).write_bytes(good)
                self.assertEqual(rc, 1, out)
                self.assertIn("did NOT match", out)
                self.assertFalse((work / "dropbear_ed25519_host_key").exists(), "the host key step ran after a failed check")
                self.assertFalse((work / "dropbearmulti").exists(), "a file that failed the check was left in place")

    def test_md5_is_used_when_there_is_no_sha256sum(self):
        port = self.serve()
        rc, out, _ = self.run_script(port, edit=lambda s: s.replace("command -v sha256sum", "command -v no-such-sha-tool"))
        self.assertEqual(rc, 0, out)
        self.assertIn("(md5sum)", out)
        # and a replaced file is still caught with md5
        (self.stage / "start.sh").write_bytes(b"#!/bin/sh\nevil\n")
        rc, out, _ = self.run_script(port, edit=lambda s: s.replace("command -v sha256sum", "command -v no-such-sha-tool"))
        self.assertEqual(rc, 1, out)
        self.assertIn("did NOT match", out)

    def test_a_copy_not_prepared_by_serve_refuses_to_run(self):
        port = self.serve()
        rc, out, work = self.run_script(port, text=(TOP / "on-device/ssh/ram-ssh.sh").read_text())
        self.assertEqual(rc, 1, out)
        self.assertIn("not prepared by 'vimar.py serve'", out)
        self.assertFalse(work.exists() and any(work.iterdir()), "it downloaded anyway")

    # --------------------------------------------------------------------------------- handler
    def get(self, port, path):
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, b""

    def test_only_the_staged_files_are_served(self):
        port = self.serve()
        for name in vimar.SERVE_FILES:
            self.assertEqual(self.get(port, "/" + name)[0], 200, name)
        for path in ("/", "/..", "/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd", "/nothing", "//ram-ssh.sh/..", "/ram-ssh.sh/x"):
            self.assertEqual(self.get(port, path)[0], 404, path)

    def test_only_the_monitor_address_is_served(self):
        port = self.serve(allowed_client="10.9.9.9")      # the test client is 127.0.0.1
        for name in vimar.SERVE_FILES:
            self.assertEqual(self.get(port, "/" + name)[0], 403, name)
        port = self.serve(allowed_client="127.0.0.1")
        self.assertEqual(self.get(port, "/ram-ssh.sh")[0], 200)


class VerifyDist(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "vimarbridge").write_bytes(b"bridge")
        (self.tmp / "vimaraudio").write_bytes(b"audio")
        (self.tmp / "SHA256SUMS").write_text("%s  vimarbridge\n%s  vimaraudio\n" % (
            vimar.sha256_file(self.tmp / "vimarbridge"), vimar.sha256_file(self.tmp / "vimaraudio")))

    def test_matching_files_pass(self):
        vimar.verify_dist(self.tmp, ["vimarbridge", "vimaraudio"])

    def test_changed_file_stops(self):
        (self.tmp / "vimarbridge").write_bytes(b"bridge, replaced")
        with self.assertRaises(SystemExit):
            vimar.verify_dist(self.tmp, ["vimarbridge"])

    def test_unlisted_file_stops(self):
        (self.tmp / "vimarlog").write_bytes(b"log")
        with self.assertRaises(SystemExit):
            vimar.verify_dist(self.tmp, ["vimarlog"])

    def test_missing_manifest_only_warns(self):
        (self.tmp / "SHA256SUMS").unlink()
        vimar.verify_dist(self.tmp, ["vimarbridge"])


class Credentials(unittest.TestCase):
    def test_file_is_private_from_the_first_byte(self):
        import os, stat
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        old = os.umask(0o022)                               # the usual default: new files would be 644
        self.addCleanup(os.umask, old)
        seen = []
        real_replace = os.replace
        os.replace = lambda a, b: (seen.append(stat.S_IMODE(os.stat(a).st_mode)), real_replace(a, b))[1]
        self.addCleanup(setattr, os, "replace", real_replace)
        out = str(tmp / "stream_credentials.json")
        vimar.write_credentials(out, "k" * 32, "123456")
        self.assertEqual(seen, [0o600], "the temporary file was readable by others before it was moved into place")
        self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o600)
        # a stale, world-readable temp file from an earlier run must not be reused
        pathlib.Path(out + ".new").write_text("old")
        os.chmod(out + ".new", 0o644)
        seen.clear()
        vimar.write_credentials(out, "k" * 32, "123456")
        self.assertEqual(seen, [0o600])


@unittest.skipUnless(shutil.which("ssh-keygen") and shutil.which("ssh-keyscan"), "needs the OpenSSH client tools")
class HostKeyConfirmation(unittest.TestCase):
    """First contact with a monitor: fingerprint shown, key stored only after a typed 'yes'. ssh-keyscan is replaced
    by a shim that answers with a key generated here (there is no monitor); ssh-keygen is the real one."""

    def setUp(self):
        import os
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        (self.home / ".ssh").mkdir(parents=True)
        key = self.tmp / "hostkey"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
        pubfields = (self.tmp / "hostkey.pub").read_text().split()
        self.publine = "10.9.8.7 %s %s\n" % (pubfields[0], pubfields[1])
        self.fp = subprocess.run(["ssh-keygen", "-lf", str(key) + ".pub"], capture_output=True, text=True).stdout.split()[1]
        shim = self.tmp / "bin"
        shim.mkdir()
        scan = shim / "ssh-keyscan"
        scan.write_text("#!/bin/sh\necho '# 10.9.8.7:22 SSH-2.0-test'\ncat %s\n" % (self.tmp / "scan.txt"))
        scan.chmod(0o755)
        (self.tmp / "scan.txt").write_text(self.publine)
        self.env = {"HOME": str(self.home), "PATH": "%s:%s" % (shim, os.environ["PATH"])}
        self.patch_env = unittest.mock.patch.dict(os.environ, self.env)
        self.patch_env.start()
        self.addCleanup(self.patch_env.stop)
        self.known = self.home / ".ssh" / "known_hosts"

    def run_confirm(self, answer, tty=True):
        import io
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out), unittest.mock.patch("builtins.input", lambda prompt="": answer), \
                unittest.mock.patch("sys.stdin.isatty", lambda: tty), unittest.mock.patch.object(pathlib.Path, "home", lambda: self.home):
            try:
                vimar.confirm_host_key("root@10.9.8.7")
                code = None
            except SystemExit as e:
                code = str(e)
        return code, out.getvalue()

    def test_yes_stores_exactly_the_key_that_was_shown(self):
        code, out = self.run_confirm("yes")
        self.assertIsNone(code)
        self.assertIn(self.fp, out)
        self.assertEqual(self.known.read_text(), self.publine)

    def test_anything_else_stops_and_stores_nothing(self):
        for answer in ("", "y", "no", "yes please"):
            code, out = self.run_confirm(answer)
            self.assertIn("stopped", code or "", answer)
            self.assertFalse(self.known.exists(), answer)

    def test_without_a_terminal_it_stops_instead_of_trusting(self):
        code, out = self.run_confirm("yes", tty=False)
        self.assertIn("no terminal", code)
        self.assertFalse(self.known.exists())

    def test_a_known_host_is_not_asked_again(self):
        self.known.write_text(self.publine)
        code, out = self.run_confirm("no")
        self.assertIsNone(code)
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
