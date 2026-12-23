#!/usr/bin/env python3
"""PC-side helper for the Vimar K40955 local integration.

The same commands work on Windows, Linux and macOS (on Windows type "python", elsewhere "python3").
Needs Python 3.8 or newer and the "ssh" program (built into Windows 10/11, Linux and macOS).

    python tools/vimar.py serve                   offer the SSH server and your key to the monitor (step 2)
    python tools/vimar.py backup  <MONITOR_IP>    copy the monitor's whole flash to this PC and verify it (step 2)
    python tools/vimar.py install <MONITOR_IP>    install the bridge, audio helper, Lua patch and key lock (step 3)
    python tools/vimar.py status  <MONITOR_IP>    show what is running on the monitor
    python tools/vimar.py getkey  <MONITOR_IP>    read the video stream key from the running monitor (docs/get-stream-key.md)
    python tools/vimar.py keyguard <MONITOR_IP>   check the saved stream key and save the monitor's key state (docs/key-rotation.md)
    python tools/vimar.py webhook-ids FILE...     give the two webhooks a secret, unguessable name in YOUR copies (docs/06-security.md)

Run it from the top folder of this kit. Add -h to a command for its options.
"""
import argparse
import functools
import hashlib
import http.server
import os
import ipaddress
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path

TOP = Path(__file__).resolve().parent.parent
REMOTE = "/mntfs/vimarbridge"
SSH_OPTS = ["-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=15"]
BOOT_HOOK = "[ -x /mntfs/vimarbridge/boot.sh ] && /mntfs/vimarbridge/boot.sh &"


def die(msg):
    sys.exit("\nERROR: " + msg)


def step(msg):
    print("\n== " + msg, flush=True)


# ------------------------------------------------------------------------------------------- ssh
def target(host):
    if not re.fullmatch(r"[A-Za-z0-9_.@:\-]+", host):
        die("'%s' does not look like an address" % host)
    return host if "@" in host else "root@" + host


def ssh(host, command, stdin=None, capture=False, check=True, timeout=None):
    """Run one command on the monitor. Returns (exit code, output bytes if capture).
    timeout: seconds; a command that takes longer stops the program with a message (never hangs silently)."""
    if not shutil.which("ssh"):
        die("the 'ssh' program was not found. Windows: Settings > System > Optional features > OpenSSH Client.")
    if host not in _HOST_KEY_CHECKED:
        _HOST_KEY_CHECKED.add(host)
        confirm_host_key(host)
    try:
        r = subprocess.run(["ssh"] + SSH_OPTS + [target(host), command],
                           stdin=stdin if stdin is not None else subprocess.DEVNULL,
                           stdout=subprocess.PIPE if capture else None, timeout=timeout)
    except subprocess.TimeoutExpired:
        die("the monitor did not finish this command within %d s (it may be busy or hung):\n  %s" % (timeout, command[:120]))
    if r.returncode == 255:
        die("cannot log in to %s.\n"
            "  - is the address right and the monitor switched on? (ping %s)\n"
            "  - 'Permission denied': the monitor has a different key than this PC (~/.ssh/id_ed25519)\n"
            "  - 'HOST IDENTIFICATION HAS CHANGED': run   ssh-keygen -R %s   and try again"
            % (host, host.split("@")[-1], host.split("@")[-1]))
    if check and r.returncode != 0:
        die("this command failed on the monitor (exit %d):\n  %s" % (r.returncode, command))
    return r.returncode, (r.stdout if capture else b"")


_HOST_KEY_CHECKED = set()


def confirm_host_key(host):
    """First contact with a monitor: show its SSH host key fingerprint and have it compared with the one the monitor
    printed on its console (ram-ssh.sh, docs/02). Without this, ssh's accept-new would trust whatever answers first,
    and install would then send the MQTT password to it. An address that is already in known_hosts is left to ssh."""
    name = host.split("@")[-1]
    if not (shutil.which("ssh-keyscan") and shutil.which("ssh-keygen")):
        print("NOTE: ssh-keyscan/ssh-keygen not found: the monitor's SSH key cannot be shown for checking.")
        return
    known = Path.home() / ".ssh" / "known_hosts"
    if known.is_file() and subprocess.run(["ssh-keygen", "-F", name, "-f", str(known)],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        return
    scan = subprocess.run(["ssh-keyscan", "-t", "ed25519", "-T", "8", name], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    keys = b"".join(ln + b"\n" for ln in scan.stdout.splitlines() if ln.strip() and not ln.startswith(b"#"))
    if not keys:
        return                                   # not reachable: ssh() will say so with the usual hints
    info = subprocess.run(["ssh-keygen", "-lf", "-"], input=keys, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    parts = info.stdout.decode("ascii", "replace").split()
    fp = parts[1] if len(parts) > 1 else "(cannot be shown)"
    print("\nFirst connection to %s. Its SSH host key fingerprint is:\n\n    %s\n\n"
          "The monitor printed the same value on its console ('Fingerprint: SHA256:...', end of step 3 in\n"
          "docs/02-root-and-backup.md; after the permanent install: ssh-keygen -lf of its host key). If it is different,\n"
          "something else is answering: stop." % (name, fp))
    if not sys.stdin.isatty():
        die("cannot ask here (no terminal). Connect once by hand, compare the fingerprint, then run this again:\n  ssh %s" % target(host))
    if input("Type yes if it is the same: ").strip().lower() != "yes":
        die("stopped: the fingerprint was not confirmed")
    known.parent.mkdir(mode=0o700, exist_ok=True)
    with open(known, "ab") as f:
        f.write(keys)


def upload(host, local, remote, mode):
    """Copy a local file to the monitor (written as <remote>.new first, then moved into place)."""
    with open(local, "rb") as f:
        # umask 077: the .new file is private while it is written (bridge.conf holds the MQTT password)
        ssh(host, "umask 077; cat > %s.new && chmod %s %s.new && mv %s.new %s" % (remote, mode, remote, remote, remote), stdin=f)
    _, out = ssh(host, "sha256sum %s" % remote, capture=True)
    if out[:64].decode("ascii", "replace") != sha256_file(local):
        die("%s did not arrive intact on the monitor" % remote)


def download(host, remote, local):
    with open(local, "wb") as f:
        r = subprocess.run(["ssh"] + SSH_OPTS + [target(host), "cat %s" % remote], stdin=subprocess.DEVNULL, stdout=f)
    if r.returncode != 0:
        die("cannot read %s from the monitor" % remote)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def unix_text(path):
    """File content with Unix line ends and no byte-order mark (Windows editors add both)."""
    data = Path(path).read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.replace(b"\r\n", b"\n")


def is_arm_program(path):
    head = Path(path).read_bytes()[:20]
    return len(head) == 20 and head[:4] == b"\x7fELF" and head[18:20] == b"\x28\x00"


def need(path, hint):
    if not Path(path).is_file():
        die("%s is missing.\n  %s" % (path, hint))
    return Path(path)


DIST_HINT = "Unzip the ready-made programs from the Releases page into the 'dist' folder, or build them (docs/building.md)."


def verify_dist(dist, names):
    """Check the programs about to be sent to the monitor against dist/SHA256SUMS (written by build.sh and shipped in
    the kit). It catches a damaged or half-copied dist folder and a program swapped on its own; it cannot prove the
    kit itself is the real one: for that check the downloaded zip (docs/06-security.md)."""
    sums = Path(dist) / "SHA256SUMS"
    if not sums.is_file():
        print("WARNING: %s is missing, so the programs in %s cannot be checked against the build." % (sums, dist))
        return
    expected = {}
    for line in sums.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](\S+)", line.strip())
        if m:
            expected[m.group(2)] = m.group(1).lower()
    for name in names:
        if name not in expected:
            die("%s is not listed in %s. Use the dist folder of one kit or one build." % (name, sums))
        if sha256_file(Path(dist) / name) != expected[name]:
            die("%s does not match %s: the file is damaged or was replaced.\n"
                "  Unpack the kit again (and check the zip, docs/06-security.md), or rebuild." % (Path(dist) / name, sums))


# ----------------------------------------------------------------------------------------- serve
SERVE_FILES = ("ram-ssh.sh", "dropbearmulti", "authorized_keys", "start.sh", "make-permanent.sh")


def _sums(stage, names, algo):
    return "\n".join("%s  %s" % (hashlib.new(algo, (stage / n).read_bytes()).hexdigest(), n) for n in names)


def stage_recovery_files(stage, multi, pubkey_line, ssh_dir):
    """Put the files the monitor will fetch into `stage`. ram-ssh.sh gets the checksums of all the others written
    into it, so that the ONE hash typed on the serial console (see cmd_serve) covers every file that follows.
    Returns (sha256, md5) of the staged ram-ssh.sh."""
    shutil.copy(multi, stage / "dropbearmulti")
    (stage / "authorized_keys").write_bytes(pubkey_line.encode() + b"\n")
    for name in ("start.sh", "make-permanent.sh"):
        (stage / name).write_bytes(unix_text(need(Path(ssh_dir) / name, "The kit is incomplete.")))
    others = [n for n in SERVE_FILES if n != "ram-ssh.sh"]
    script = unix_text(need(Path(ssh_dir) / "ram-ssh.sh", "The kit is incomplete.")).decode("utf-8")
    for marker in ("@SUMS_SHA256@", "@SUMS_MD5@"):
        if script.count(marker) != 1:
            die("ram-ssh.sh does not contain the placeholder %s exactly once (kit damaged?)" % marker)
    script = script.replace("@SUMS_SHA256@", _sums(stage, others, "sha256")).replace("@SUMS_MD5@", _sums(stage, others, "md5"))
    (stage / "ram-ssh.sh").write_bytes(script.encode("utf-8"))
    return (hashlib.sha256(script.encode("utf-8")).hexdigest(), hashlib.md5(script.encode("utf-8")).hexdigest())


def make_serve_handler(stage, allowed_client=None):
    """HTTP handler that serves exactly the staged files (no directory listing, no other path), and only to
    `allowed_client` (the monitor's address) when given."""
    allowed = {"/" + n for n in SERVE_FILES}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(stage), **kwargs)

        def _permitted(self):
            if allowed_client and self.client_address[0] != allowed_client:
                self.log_message("REFUSED: %s is not the monitor (%s). If the monitor really connects from "
                                 "another address, start with --any-client.", self.client_address[0], allowed_client)
                self.send_error(403)
                return False
            if self.path.split("?", 1)[0] not in allowed:
                self.send_error(404)
                return False
            return True

        def do_GET(self):
            if self._permitted():
                super().do_GET()

        def do_HEAD(self):
            if self._permitted():
                super().do_HEAD()

    return Handler


def cmd_serve(a):
    dist = Path(a.dist)
    multi = need(dist / "dropbearmulti", DIST_HINT)
    if not is_arm_program(multi):
        die("%s is not a program for the monitor (ARM)" % multi)
    verify_dist(dist, ["dropbearmulti"])
    key = Path(a.key).expanduser()
    if not key.is_file():
        die("your SSH key %s does not exist yet. Create it first:\n  ssh-keygen -t ed25519\n"
            "(press Enter at every question)" % key)
    pub = key.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    if len(pub) != 1 or not pub[0].startswith("ssh-"):
        die("%s is not a public SSH key (it must be the .pub file)" % key)

    ip = a.bind
    if not ip:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((a.monitor, 9))
            ip = s.getsockname()[0]
        except OSError:
            ip = None
        finally:
            s.close()
        if not ip or ipaddress.ip_address(ip) not in ipaddress.ip_network(a.monitor + "/24", strict=False):
            die("this PC does not seem to be connected to the monitor's Wi-Fi (its address there is %s, the monitor is %s).\n"
                "  Join the monitor's Wi-Fi first, then start this command again.\n"
                "  (The files are offered only on the address this PC has on the monitor's network, never on all\n"
                "  interfaces. If your setup is unusual, give that address with --bind.)" % (ip or "unknown", a.monitor))

    stage = Path(tempfile.mkdtemp(prefix="vimar-serve-"))    # mkdtemp: private to this user (mode 700)
    sha, md5 = stage_recovery_files(stage, multi, pub[0], TOP / "on-device" / "ssh")
    handler = make_serve_handler(stage, None if a.any_client else a.monitor)
    try:
        httpd = http.server.ThreadingHTTPServer((ip, a.port), handler)
    except OSError as e:
        shutil.rmtree(stage, ignore_errors=True)
        die("cannot open %s:%d (%s). Is this command already running in another window?" % (ip, a.port, e))
    extra = "" if a.port == 8000 else " %d" % a.port
    get = "wget -O /tmp/r.sh http://%s:%d/ram-ssh.sh" % (ip, a.port)
    run = "sh /tmp/r.sh %s%s" % (ip, extra)
    print("\nOffering the SSH server and your key (%s) to the monitor on %s:%d, to the monitor only." % (key.name, ip, a.port))
    print("Windows: if the firewall asks, allow Python on this network (Windows calls the monitor's Wi-Fi 'public' by\n"
          "default; that is fine, the files are only offered to the monitor's address while this command runs).\n")
    print("Now type this ONE line on the monitor (serial console), then press Enter. The part in the middle checks the")
    print("script before it runs; the script then checks every other file it downloads:\n")
    print('    %s && echo "%s  /tmp/r.sh" | sha256sum -c - && %s\n' % (get, sha, run))
    print("If the monitor says 'sha256sum: not found', use this line instead:\n")
    print('    %s && echo "%s  /tmp/r.sh" | md5sum -c - && %s\n' % (get, md5, run))
    print("If it prints 'FAILED' or 'did NOT match', do not go on. Each file the monitor fetches is listed below.")
    print("When the monitor prints 'OK', press Ctrl+C here.\n", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        httpd.server_close()
        shutil.rmtree(stage, ignore_errors=True)


# ---------------------------------------------------------------------------------------- backup
def read_stream(host, command, sink=None, total=0):
    """Run a command on the monitor and hash (and optionally save) everything it prints."""
    p = subprocess.Popen(["ssh"] + SSH_OPTS + [target(host), command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    h, n, shown = hashlib.sha256(), 0, -1
    while True:
        chunk = p.stdout.read(1 << 18)
        if not chunk:
            break
        h.update(chunk)
        n += len(chunk)
        if sink:
            sink.write(chunk)
        if n >> 22 != shown:
            shown = n >> 22
            print("\r   %4d / %d MB" % (n >> 20, total >> 20), end="", flush=True)
    print("\r   %4d / %d MB" % (n >> 20, total >> 20))
    if p.wait() != 0:
        die("reading from the monitor failed (%s).\n"
            "  In the recovery shell the flash nodes are created by ram-ssh.sh - did it print 'OK'?" % command)
    return h.hexdigest(), n


def cmd_backup(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    step("reading the partition table")
    _, table = ssh(a.monitor, "cat /proc/mtd", capture=True)
    table = table.decode("ascii", "replace")
    print(table.strip())
    parts = [(int(m.group(1)), int(m.group(2), 16), m.group(3))
             for m in re.finditer(r'^mtd(\d+):\s+([0-9a-fA-F]+)\s+[0-9a-fA-F]+\s+"([^"]*)"', table, re.M)]
    if not parts:
        die("no flash partitions found on the monitor")
    whole = [p for p in parts if p[2] == "all"]
    todo = whole if whole else parts          # the 'all' partition already contains every other one
    (out / "proc_mtd.txt").write_text(table, encoding="ascii", errors="replace")

    for num, size, name in todo:
        file = out / ("nand_all.bin" if name == "all" else "mtd%d_%s.bin" % (num, re.sub(r"\W", "_", name)))
        step("copying mtd%d '%s' (%d MB) to %s" % (num, name, size >> 20, file))
        part = file.with_name(file.name + ".part")
        with open(part, "wb") as f:
            digest, got = read_stream(a.monitor, "cat /dev/mtd%d" % num, f, size)
        if got != size:
            die("got %d bytes, expected %d - the copy is incomplete, try again" % (got, size))
        step("verifying (the monitor reads its flash a second time)")
        rc, remote = ssh(a.monitor, "sha256sum /dev/mtd%d" % num, capture=True, check=False)
        if rc == 0 and re.fullmatch(r"[0-9a-f]{64}", remote[:64].decode("ascii", "replace")):
            second = remote[:64].decode()
        else:
            second, _ = read_stream(a.monitor, "cat /dev/mtd%d" % num, None, size)
        if second != digest:
            die("the two readings differ - do not continue. Run the backup again; if it keeps failing, stop here.")
        if file.exists():
            file.unlink()
        part.rename(file)
        file.with_name(file.name + ".sha256").write_text("%s  %s\n" % (digest, file.name), encoding="ascii")
        print("OK  %s  sha256 %s" % (file, digest))

    print("\nBackup complete and verified. Copy the folder '%s' to a second safe place (USB stick, NAS)." % out)
    print("It contains your monitor's keys and Wi-Fi password: never upload or share it.")


# --------------------------------------------------------------------------------------- install
def read_conf(path):
    conf = {}
    for line in unix_text(path).decode("utf-8", "replace").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            conf[k.strip()] = v.strip()
    return conf


def patch_tool(script, src, dst, *opts):
    """Run one of the patch tools of this kit. Returns (ok, message)."""
    r = subprocess.run([sys.executable, "-I", str(script), *opts, str(src), str(dst)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return r.returncode == 0, r.stdout.decode("utf-8", "replace").strip()


def cmd_install(a):
    host = a.monitor
    dist = Path(a.dist)
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(work, 0o700)               # copies of the monitor's firmware and of bridge.conf pass through here
    except OSError:
        pass

    step("checking the files on this PC")
    for name in ("vimarbridge", "vimaraudio", "vimarlog"):
        if not is_arm_program(need(dist / name, DIST_HINT)):
            die("%s is not a program for the monitor (ARM)" % (dist / name))
    verify_dist(dist, ["vimarbridge", "vimaraudio", "vimarlog"])
    boot = need(TOP / "on-device" / "boot.sh", "The kit is incomplete.")
    conf_path = need(a.conf, "Copy on-device/bridge.conf.example to bridge.conf and fill in your values (docs/03-on-device.md).")
    conf = read_conf(conf_path)
    for k in ("host", "user", "pass"):
        if not conf.get(k) or (conf[k].startswith("<") and conf[k].endswith(">")):
            die("%s: fill in '%s='" % (conf_path, k))
    try:
        ipaddress.IPv4Address(conf["host"])
    except ValueError:
        die("%s: host= must be an IP address like 192.168.1.10 (names do not work on the monitor)" % conf_path)
    if conf.get("cert") != REMOTE + "/broker.pem":
        die("%s: keep the line  cert=%s/broker.pem" % (conf_path, REMOTE))
    port = int(conf.get("port", "8883"))
    ha_ip = a.ha_ip or conf["host"]
    try:
        ipaddress.IPv4Address(ha_ip)
    except ValueError:
        die("--ha-ip must be an IP address")
    print("MQTT broker %s:%d, user %s; Home Assistant (go2rtc) at %s" % (conf["host"], port, conf["user"], ha_ip))

    pem = Path(a.cert)
    if not pem.is_file():
        step("fetching the broker's certificate from %s:%d" % (conf["host"], port))
        try:
            socket.setdefaulttimeout(10)
            text = ssl.get_server_certificate((conf["host"], port))
        except Exception as e:
            die("could not get the certificate (%s).\n  Is the MQTT broker reachable with TLS on port %d? See docs/04-home-assistant.md (4.1)."
                % (e, port))
        pem.write_bytes(text.replace("\r\n", "\n").encode("ascii"))
        print("saved as %s" % pem)
    if b"BEGIN CERTIFICATE" not in pem.read_bytes():
        die("%s is not a certificate (PEM)" % pem)

    step("checking the monitor")
    rc, _ = ssh(host, "[ -x /mntfs/dropbear/start.sh ]", check=False)
    if rc != 0:
        die("the permanent SSH server is not installed on this monitor yet (docs/02-root-and-backup.md)")

    lua_file = keylock_file = hq_file = None
    if not a.no_lua:
        step("Lua patch: video on the phone while the monitor rings")
        tool = TOP / "on-device" / "lua-patch" / "make_patch.py"
        orig_md5, patched_md5 = re.search(r'ORIG, PATCHED = "([0-9a-f]{32})", "([0-9a-f]{32})"', tool.read_text()).groups()
        src = work / "base.lua"
        download(host, "/usr/local/app/luaprj/src/base/base.lua", src)
        if hashlib.md5(src.read_bytes()).hexdigest() == patched_md5:
            print("already installed and active on this monitor - kept")
        else:
            ok, msg = patch_tool(tool, src, work / "base.lua.patched")
            if ok:
                lua_file = work / "base.lua.patched"
                print("patched (%s)" % msg)
            else:
                print("SKIPPED: your monitor's base.lua is not the analysed one (firmware V401R001B002): %s\n"
                      "         Everything else works; only 'video during the ring' is not available.\n"
                      "         In home-assistant/door_view.yaml set  autostart_ringing: false" % msg)
    if not a.no_keylock:
        step("key lock: keeps the video key from changing every 7 days")
        src = work / "mainapp"
        download(host, "/usr/local/app/mainapp", src)
        ok, msg = patch_tool(TOP / "on-device" / "keylock" / "make_keylock.py", src, work / "mainapp.keylock")
        if ok:
            keylock_file = work / "mainapp.keylock"
            print("patched (%s)" % msg)
            ok, msg = patch_tool(TOP / "on-device" / "keylock" / "make_keylock.py", src, work / "mainapp.hq", "--hq")
            if ok:
                hq_file = work / "mainapp.hq"
                print("HQ video build (%s), switched on from Home Assistant" % msg)
        else:
            print("SKIPPED: your monitor's mainapp is not the analysed one (firmware V401R001B002): %s\n"
                  "         WARNING: without the key lock the video stops after at most 7 days, until you\n"
                  "         fetch a new stream key (docs/04-home-assistant.md, 4.2)." % msg)

    step("copying to the monitor")
    ssh(host, "mkdir -p %s/lua" % REMOTE)
    conf_clean = work / "bridge.conf.upload"
    conf_clean.write_bytes(unix_text(conf_path))
    upload(host, conf_clean, REMOTE + "/bridge.conf", "600")
    conf_clean.unlink()
    pem_clean = work / "broker.pem.upload"
    pem_clean.write_bytes(unix_text(pem))
    upload(host, pem_clean, REMOTE + "/broker.pem", "644")
    pem_clean.unlink()
    print("bridge.conf, broker.pem")
    # keep the previous programs as *.prev (roll back: see docs/03-on-device.md)
    ssh(host, "cd %s && for f in vimarbridge vimaraudio vimarlog boot.sh keyguard.sh media.conf; do [ -e $f ] && cp -p $f $f.prev; done; true" % REMOTE)
    upload(host, dist / "vimarbridge", REMOTE + "/vimarbridge", "755")
    upload(host, dist / "vimaraudio", REMOTE + "/vimaraudio", "755")
    upload(host, dist / "vimarlog", REMOTE + "/vimarlog", "755")
    boot_clean = work / "boot.sh.upload"
    boot_clean.write_bytes(unix_text(boot))
    upload(host, boot_clean, REMOTE + "/boot.sh", "755")
    boot_clean.unlink()
    kg_clean = work / "keyguard.sh.upload"
    kg_clean.write_bytes(unix_text(need(TOP / "on-device" / "keyguard.sh", "The kit is incomplete.")))
    upload(host, kg_clean, REMOTE + "/keyguard.sh", "755")
    kg_clean.unlink()
    print("vimarbridge, vimaraudio, vimarlog, boot.sh, keyguard.sh")
    ssh(host, "cd %s && printf 'ha_ip=%s\\n' > media.conf && chmod 644 media.conf && rm -f disable disable-audio" % (REMOTE, ha_ip))
    if lua_file:
        upload(host, lua_file, REMOTE + "/lua/base.lua", "644")
        print("lua/base.lua")
    if keylock_file:
        _, cur = ssh(host, "sha256sum %s/app/mainapp 2>/dev/null; true" % REMOTE, capture=True)
        if cur[:64].decode("ascii", "replace") == sha256_file(keylock_file):
            print("app/mainapp (key lock) already installed")
        else:
            ssh(host, "rm -rf %s/app.new && mkdir -p %s/app.new" % (REMOTE, REMOTE))
            upload(host, keylock_file, REMOTE + "/app.new/mainapp", "755")
            ssh(host, "rm -rf %s/app.prev; [ -d %s/app ] && mv %s/app %s/app.prev; mv %s/app.new %s/app"
                % (REMOTE, REMOTE, REMOTE, REMOTE, REMOTE, REMOTE))
            print("app/mainapp (key lock)")
    if hq_file:
        _, cur = ssh(host, "sha256sum %s/app-hq/mainapp 2>/dev/null; true" % REMOTE, capture=True)
        if cur[:64].decode("ascii", "replace") == sha256_file(hq_file):
            print("app-hq/mainapp (HQ video) already installed")
        else:
            ssh(host, "rm -rf %s/app-hq.new && mkdir -p %s/app-hq.new" % (REMOTE, REMOTE))
            upload(host, hq_file, REMOTE + "/app-hq.new/mainapp", "755")
            ssh(host, "rm -rf %s/app-hq; mv %s/app-hq.new %s/app-hq" % (REMOTE, REMOTE, REMOTE))
            print("app-hq/mainapp (HQ video, off until switched on in Home Assistant)")
    ssh(host, "grep -q vimarbridge/boot.sh /mntfs/dropbear/start.sh || echo '%s' >> /mntfs/dropbear/start.sh; sync" % BOOT_HOOK)
    _, hook = ssh(host, "grep -c vimarbridge/boot.sh /mntfs/dropbear/start.sh", capture=True)
    if hook.strip() != b"1":
        die("the start line was not added to /mntfs/dropbear/start.sh")
    print("start at boot: on")

    if a.reboot:
        step("restarting the monitor")
        ssh(host, "reboot", check=False)
        print("Wait about 3 minutes, then:   %s tools/vimar.py status %s" % (Path(sys.executable).stem, host))
    else:
        print("\nInstalled. Restart the monitor to start everything:")
        print("    ssh %s reboot" % target(host))
        print("Wait about 3 minutes, then check:")
        print("    %s tools/vimar.py status %s" % (Path(sys.executable).stem, host))



# ---------------------------------------------------------------------------------------- getkey


def valid_key(k):
    return len(k) == 32 and re.fullmatch(r"[0-9A-Za-z]{32}", k) is not None


def write_credentials(out, stream_key, auth_code):
    import json
    data = {"stream_key": stream_key, "auth_code": auth_code}
    tmp = out + ".new"
    try:
        os.unlink(tmp)                      # never reuse an older file: it may have looser permissions
    except FileNotFoundError:
        pass
    # created private (600) from the first byte; on Windows the mode is ignored and the user profile's ACL applies
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, out)
    try:
        os.chmod(out, 0o600)
    except OSError:
        pass


# ---------------------------------------------------------------------------- stream key: probe
def load_probe():
    """The relay's own key check (home-assistant/quii_lan.py --probe), usable from here. None if this PC lacks 'cryptography'."""
    import importlib.util
    path = TOP / "home-assistant" / "quii_lan.py"
    if not path.exists():
        return None
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        spec = importlib.util.spec_from_file_location("quii_lan_probe", str(path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception:
        return None
    mod.Cipher, mod.algorithms, mod.modes = Cipher, algorithms, modes
    return mod


def real_address(host):
    """The address to connect to. 'host' may be an ssh alias from ~/.ssh/config (Host vimar): ask ssh what it resolves to."""
    name = host.split("@")[-1]
    try:
        ipaddress.ip_address(name)
        return name
    except ValueError:
        pass
    try:
        r = subprocess.run(["ssh", "-G", name], capture_output=True, text=True, timeout=10)
        for ln in r.stdout.splitlines():
            if ln.startswith("hostname "):
                return ln.split(None, 1)[1].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return name


def probe_key(mod, host, key, auth, seconds=3.0):
    """Ask the monitor if it accepts this stream key. Returns (exit code, text). 0 = accepted, 3 = no reply (wrong/rotated key)."""
    import contextlib, io, json
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"stream_key": key, "auth_code": auth}, f)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                rc = mod.probe(real_address(host), tmp, 1, 1, seconds)
            except Exception as e:           # never let a probe problem look like "key wrong"
                print("PROBE error: %s: %s" % (type(e).__name__, e))
                rc = 1
        return rc, buf.getvalue().strip()
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def read_credentials(path):
    import json
    try:
        d = json.load(open(path, encoding="utf-8"))
        if valid_key(d.get("stream_key", "")) and d.get("auth_code"):
            return d["stream_key"], d["auth_code"]
    except (ValueError, OSError, AttributeError):
        pass
    return None, None


# --------------------------------------------------------------------------------------- getkey
def cmd_getkey(a):
    """Reads the key and writes a log (default work/getkey.log, no secrets in it) so that a failure is never silent:
    the last line is always 'RESULT: OK ...' or 'RESULT: FAILED ...', and a failure also prints what was checked."""
    import time
    logpath = Path(a.log) if a.log else TOP / "work" / "getkey.log"
    try:
        logpath.parent.mkdir(parents=True, exist_ok=True)
        logf = open(logpath, "a", encoding="utf-8")
    except OSError as e:
        print("(cannot write the log %s: %s - continuing without)" % (logpath, e))
        logf = None

    def glog(msg, show=False):
        if logf:
            logf.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
            logf.flush()
        if show:
            print(msg)

    glog("---- getkey %s (vimar.py)" % a.monitor)
    try:
        _getkey(a, glog)
    except SystemExit as e:
        msg = str(e.code) if e.code not in (None, 0) else ""
        glog("RESULT: FAILED - " + " ".join(msg.split()))
        if logf:
            logf.close()
        if msg:
            sys.stderr.write("\nRESULT: FAILED (details in %s)\n" % logpath)
        raise
    except KeyboardInterrupt:
        glog("RESULT: FAILED - interrupted")
        raise
    except Exception as e:                  # a bug here must not look like a silent stop either
        glog("RESULT: FAILED - %s: %s" % (type(e).__name__, e))
        sys.stderr.write("\nRESULT: FAILED - unexpected %s: %s (details in %s)\n" % (type(e).__name__, e, logpath))
        raise
    glog("RESULT: OK")
    print("RESULT: OK (log: %s)" % logpath)
    if logf:
        logf.close()


def _getkey(a, glog):
    import json
    host = a.monitor
    vg = need(Path(a.dist) / "vgetkey", DIST_HINT)
    verify_dist(a.dist, ["vgetkey"])
    if not is_arm_program(vg):
        die("%s is not a program for the monitor (ARM)" % vg)

    step("finding mainapp on the monitor")
    _, out = ssh(host, "pidof mainapp", capture=True, check=False, timeout=30)
    pids = out.decode("ascii", "replace").split()
    glog("mainapp pids: %s" % (pids or "none"))
    if not pids:
        die("mainapp is not running. Wait a minute after boot, then try again.")

    # what we already have (never printed)
    saved_key, saved_auth = None, None
    for cand in (a.verify, a.from_file, a.out):
        if cand and Path(cand).exists():
            saved_key, saved_auth = read_credentials(cand)
            if saved_key:
                break

    key, auth_mem, how = "", "", "label"
    step("copying the reader to the monitor (/tmp, removed afterwards)")
    try:
        upload(host, vg, "/tmp/vgetkey", "755")

        step("reading the stream key and auth token from mainapp's memory")
        for pid in pids:
            rc, res = ssh(host, "/tmp/vgetkey -k -l %s %s" % (a.label, pid), capture=True, check=False, timeout=180)
            good = sorted({ln.strip() for ln in res.decode("ascii", "replace").splitlines() if valid_key(ln.strip())})
            glog("pid %s: label search rc=%s, %d value(s) next to %r" % (pid, rc, len(good), a.label))
            if len(good) > 1:
                die("found %d different 32-char values near the %r label; cannot choose.\n"
                    "  Look by hand (docs/get-stream-key.md) and pass the right one with --key." % (len(good), a.label))
            if good:
                key = good[0]
                _, ares = ssh(host, "/tmp/vgetkey -b '%s' '%s' %s" % (a.auth_open, a.auth_close, pid),
                              capture=True, check=False, timeout=180)
                toks = sorted({ln.strip() for ln in ares.decode("ascii", "replace").splitlines()
                               if re.fullmatch(r"[0-9A-Za-z]{16,128}", ln.strip())})
                if len(toks) == 1:
                    auth_mem = toks[0]
                break

        if not key and not a.key:
            key = fallback_key(a, glog, host, pids, saved_key, saved_auth or a.auth or "")
            how = "candidate search, tested against the monitor" if key else how
    finally:
        try:
            ssh(host, "rm -f /tmp/vgetkey", check=False, timeout=30)
        except SystemExit:
            glog("could not remove /tmp/vgetkey on the monitor (it is gone at the next reboot)")

    if a.key:                       # user supplied it explicitly -> trust that
        key, how = a.key, "--key"
    if not key:
        die("could not find the stream key in mainapp (log and checks above).\n"
            "  See docs/get-stream-key.md to look by hand, or pass it with --key.")
    if not valid_key(key):
        die("the stream key must be 32 letters/digits")
    masked = key[:4] + "..." + key[-4:]
    print("stream key found (%s, 32 chars; %s)" % (masked, how))
    glog("stream key found %s via %s" % (masked, how))

    # --- verify against a known-good file, if asked ---
    if a.verify:
        try:
            kj = json.load(open(a.verify, encoding="utf-8"))
        except (ValueError, OSError) as e:
            die("cannot read %s: %s" % (a.verify, e))
        if kj.get("stream_key") != key:
            die("VERIFY FAILED: the key from memory does NOT match %s.\n"
                "  The label may be wrong, or that file is stale (the monitor changes its key: docs/key-rotation.md). Nothing written." % a.verify)
        print("VERIFY OK: the key from memory matches %s" % a.verify)
        if auth_mem and kj.get("auth_code"):
            print("VERIFY %s: the auth token from memory %s the one in %s"
                  % (("OK", "matches", a.verify) if auth_mem == kj["auth_code"]
                     else ("DIFF", "differs from", a.verify)))

    if a.no_write:
        print("(--no-write: nothing saved)")
        return

    # --- auth_code (only needed to write the file): --auth > --from > memory > existing file > ask ---
    auth = a.auth
    if not auth and a.from_file and Path(a.from_file).exists():
        try:
            auth = json.load(open(a.from_file, encoding="utf-8")).get("auth_code")
            if auth:
                print("auth_code taken from %s" % a.from_file)
        except (ValueError, OSError):
            pass
    if not auth and auth_mem:
        auth = auth_mem
        print("auth_code read from the monitor")
    if not auth and Path(a.out).exists():
        try:
            auth = json.load(open(a.out, encoding="utf-8")).get("auth_code")
        except (ValueError, OSError):
            pass
    if not auth:
        auth = input("Enter the auth code: ").strip()
    if not auth:
        die("no auth code found or given (use --auth, or --from an existing stream_credentials.json)")
    write_credentials(a.out, key, auth)
    glog("wrote %s" % a.out)
    print("\nwrote %s  (stream_key %s, auth_code set)" % (a.out, masked))
    print("Copy it to Home Assistant at /config/vimar/stream_credentials.json (docs/04-home-assistant.md, 4.2).")


def fallback_key(a, glog, host, pids, saved_key, auth):
    """The label search found nothing. Say why (so it is never a silent failure) and try a label-free search whose
    candidates are each tested against the monitor, so only a key that really works is accepted.
    Nothing printed or logged here contains a key value."""
    step("the %r label search found nothing: checking why" % a.label)
    pid = pids[0]
    mod = load_probe()
    host_ip = host
    # 1. does the key we already have still work? (the answer that matters most)
    if saved_key and auth and mod:
        rc, txt = probe_key(mod, host_ip, saved_key, auth, 3.0)
        if rc in (0, 4):
            msg = ("the saved stream key is still ACCEPTED by the monitor: nothing has changed, the reader just does not find "
                   "the key's place in memory. You do not need a new key (use --key or keep the file you have).")
        elif rc == 3:
            msg = ("the saved stream key is NOT accepted any more (no reply): the monitor changed its key (docs/key-rotation.md)")
        else:
            msg = "key test of the saved key inconclusive: " + txt
        print("  " + msg)
        glog("check saved key: " + msg)
    else:
        why = ("no saved stream_credentials.json found (--verify/--from/--out)" if not saved_key else
               "no auth code available" if not auth else "this PC has no 'cryptography' module (pip install cryptography)")
        print("  (the saved key was not tested: %s)" % why)
        glog("saved key not tested: " + why)
    # 2. what the monitor looks like
    _, o = ssh(host, "echo exe=$(readlink /proc/%s/exe); echo up=$(cut -d. -f1 /proc/uptime); "
                     "[ -x /mntfs/vimarbridge/keyguard.sh ] && /mntfs/vimarbridge/keyguard.sh status || "
                     "echo \"synctime=$(sed -n 's/^SyncTime=//p' /mntfs/wifi/npc_nts_client_config.ini | tr -d '\\r') now=$(date +%%s)\"" % pid,
               capture=True, check=False, timeout=30)
    for ln in o.decode("ascii", "replace").splitlines():
        glog("monitor: " + ln.strip())
    print("  monitor state is in the log (%s)" % "exe, uptime, SyncTime, key-guard state")
    # 3. label-free candidates, each tested against the monitor
    if not (auth and mod):
        print("  (no candidate search: it needs the auth code and 'cryptography' on this PC; pass --from <your stream_credentials.json>)")
        glog("no candidate search (auth/cryptography missing)")
        return ""
    rc, res = ssh(host, "/tmp/vgetkey -K %s" % pid, capture=True, check=False, timeout=240)
    cands = []
    for ln in res.decode("ascii", "replace").splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[0] in ("near", "far") and valid_key(parts[1]):
            cands.append(parts[1])
    glog("candidate search (-K) rc=%s: %d candidate(s)" % (rc, len(cands)))
    if not cands:
        print("  the candidate search found no 32-character values%s" % (" (this reader is too old: rebuild dist/vgetkey)" if rc == 2 else ""))
        return ""
    print("  testing %d candidate(s) against the monitor (each wrong one is simply ignored by it) ..." % len(cands))
    for i, c in enumerate(cands[:80]):
        rc, _ = probe_key(mod, host_ip, c, auth, 2.0)
        if rc in (0, 4):
            glog("candidate %d accepted by the monitor" % (i + 1))
            return c
    glog("no candidate was accepted (%d tested)" % min(len(cands), 80))
    print("  none of the %d candidates was accepted by the monitor" % min(len(cands), 80))
    return ""


# ------------------------------------------------------------------------------------- keyguard
def cmd_keyguard(a):
    """Check that the saved stream key works NOW, then save the monitor's key state as the one the key guard restores."""
    host = a.monitor
    key, auth = read_credentials(a.creds)
    if not key:
        die("%s not found or has no stream_key/auth_code.\n  Give the file Home Assistant uses with --creds." % a.creds)
    step("does the monitor accept the key in %s?" % a.creds)
    mod = load_probe()
    if mod is None:
        die("this PC needs the Python module 'cryptography' for the key test (pip install cryptography),\n"
            "  or run with --force to save the monitor's current state without the test.") if not a.force else \
            print("(no key test: --force)")
    else:
        rc, txt = probe_key(mod, host, key, auth, 4.0)
        print("  " + txt)
        if rc == 3 and not a.force:
            die("the monitor does not accept this key now, so its current state is NOT saved as the good one.\n"
                "  If the monitor changed its key, restore the old state first (docs/key-rotation.md, manual recovery).\n"
                "  Only if you are sure the key is right: --force.")
        if rc not in (0, 3, 4) and not a.force:
            die("the key test could not be completed (see the line above): the monitor was not asked, so nothing is saved.\n"
                "  Check the address / that the monitor is on, then run it again.")
    step("saving the key state on the monitor")
    rc, _ = ssh(host, "[ -x %s/keyguard.sh ]" % REMOTE, check=False, timeout=90)
    if rc != 0:
        die("keyguard.sh is not on the monitor: run   python3 tools/vimar.py install %s   first." % host)
    ssh(host, "%s/keyguard.sh snapshot && %s/keyguard.sh status" % (REMOTE, REMOTE), timeout=60)
    print("\nDone. From now on every mainapp start on the monitor restores this key state if the monitor changed it,\n"
          "and keeps SyncTime in the future (docs/key-rotation.md). Repeat after you deliberately get a new key.")


# ---------------------------------------------------------------------------------------- status
def cmd_status(a):
    ssh(a.monitor,
        "echo \"uptime: $(cut -d. -f1 /proc/uptime) s\"; echo '--- boot log (last lines)'; tail -n 25 /tmp/vb/boot.log 2>/dev/null; "
        "echo '--- running'; echo \"vimarbridge: $(pidof vimarbridge)  vimaraudio: $(pidof vimaraudio)  mainapp: $(pidof mainapp)\"; "
        "echo \"mainapp program: $(ps | grep -v -e grep -e interDebug | grep -o '/[^ ]*/mainapp' | head -n 1)\"; "
        "echo '--- switches'; ls %s | grep -E '^disable' || echo 'none (everything enabled)'; "
        "echo '--- key guard'; [ -x %s/keyguard.sh ] && %s/keyguard.sh status || echo 'not installed (python3 tools/vimar.py install)'" % (REMOTE, REMOTE, REMOTE))
    print("\nGood: 'OK: mainapp behind the bridge', 'vimaraudio started', three process numbers,\n"
          "      and (with Lua patch / key lock) 'Lua patch applied' and mainapp program = %s/app/mainapp\n"
          "      key guard: saved=yes match=yes and synctime well in the future (docs/key-rotation.md)" % REMOTE)


# ------------------------------------------------------------------------------------ webhook ids
WEBHOOK_RE = re.compile(r"(?<![A-Za-z0-9_])(vimar_k40955_(?:swipe|log))(?:_([0-9a-f]{32}))?(?![A-Za-z0-9_])")


def apply_webhook_ids(texts, rotate=False, token=lambda: __import__("secrets").token_hex(16)):
    """Give vimar_k40955_swipe and vimar_k40955_log a random suffix in every text. `texts` is {name: text}.
    A suffix that is already there is kept (so the package and go2rtc.yaml stay in step) unless rotate=True.
    Returns ({name: new text}, {webhook: suffix}). Raises ValueError if the copies disagree."""
    found = {}
    for name, text in texts.items():
        for m in WEBHOOK_RE.finditer(text):
            if m.group(2):
                if found.setdefault(m.group(1), m.group(2)) != m.group(2):
                    raise ValueError("%s: %s has a different suffix than in another file" % (name, m.group(1)))
    suffix = {k: (token() if rotate or k not in found else found[k]) for k in ("vimar_k40955_swipe", "vimar_k40955_log")}
    out = {name: WEBHOOK_RE.sub(lambda m: "%s_%s" % (m.group(1), suffix[m.group(1)]), text) for name, text in texts.items()}
    return out, suffix


def cmd_webhook_ids(a):
    paths = [Path(f) for f in a.files]
    for f in paths:
        if not f.is_file():
            die("%s does not exist" % f)
    texts = {str(f): f.read_text(encoding="utf-8") for f in paths}
    try:
        new, suffix = apply_webhook_ids(texts, a.rotate)
    except ValueError as e:
        die("%s\n  Use --rotate to give all files a new suffix." % e)
    changed = 0
    for f in paths:
        if new[str(f)] != texts[str(f)]:
            tmp = f.with_name(f.name + ".new")
            tmp.write_text(new[str(f)], encoding="utf-8", newline="")
            try:
                shutil.copymode(f, tmp)
            except OSError:
                pass
            os.replace(tmp, f)
            changed += 1
            print("updated  %s" % f)
        else:
            print("already  %s" % f)
    for k, v in suffix.items():
        print("%s -> %s_%s" % (k, k, v))
    if changed:
        print("\nNow restart Home Assistant (package) and go2rtc (go2rtc.yaml), and keep the files in step.\n"
              "The names are secrets: do not post them in an issue or a forum.")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("serve", help="offer the SSH server and your key to the monitor")
    s.add_argument("--monitor", default="192.168.111.1", help="the monitor's address in recovery mode (default %(default)s)")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--dist", default=str(TOP / "dist"), help="folder with dropbearmulti (default: dist)")
    s.add_argument("--key", default="~/.ssh/id_ed25519.pub", help="your public SSH key (default %(default)s)")
    s.add_argument("--bind", help="this PC's address on the monitor's network (default: detected; the files are never offered on all interfaces)")
    s.add_argument("--any-client", action="store_true", help="serve any computer, not only the monitor's address (only if the monitor connects from another address)")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("backup", help="copy the monitor's flash to this PC and verify it")
    s.add_argument("monitor", help="the monitor's address (192.168.111.1 in recovery mode)")
    s.add_argument("--out", default="backup", help="folder for the backup (default: backup)")
    s.set_defaults(fn=cmd_backup)

    s = sub.add_parser("install", help="install the on-device components")
    s.add_argument("monitor", help="the monitor's address on your home network")
    s.add_argument("--conf", default="bridge.conf", help="your MQTT settings (default: bridge.conf)")
    s.add_argument("--cert", default="broker.pem", help="broker certificate; fetched automatically if missing")
    s.add_argument("--ha-ip", help="Home Assistant address, if different from the MQTT broker's")
    s.add_argument("--dist", default=str(TOP / "dist"), help="folder with vimarbridge, vimaraudio and vimarlog (default: dist)")
    s.add_argument("--work", default="work", help="folder for files copied from the monitor (default: work)")
    s.add_argument("--no-lua", action="store_true", help="do not install the Lua patch")
    s.add_argument("--no-keylock", action="store_true", help="do not install the key lock")
    s.add_argument("--reboot", action="store_true", help="restart the monitor when done")
    s.set_defaults(fn=cmd_install)

    s = sub.add_parser("getkey", help="read the video stream key from the monitor (no cloud)")
    s.add_argument("monitor", help="the monitor's address on your home network")
    s.add_argument("--auth", help="auth code (the code on the monitor's back label)")
    s.add_argument("--from", dest="from_file", help="take auth_code from an existing stream_credentials.json")
    s.add_argument("--out", default="stream_credentials.json", help="file to write (default: %(default)s)")
    s.add_argument("--verify", help="compare the key with this existing stream_credentials.json and stop")
    s.add_argument("--no-write", action="store_true", help="only read/verify, do not write the file")
    s.add_argument("--label", default="DeviceKey2", help="field-name label next to the key (default: %(default)s)")
    s.add_argument("--key", help="use this stream key instead of reading it from the monitor")
    s.add_argument("--auth-open", default="app_token[", help="marker before the auth token in memory")
    s.add_argument("--auth-close", default="]", help="marker after the auth token in memory")
    s.add_argument("--log", help="log file (default: work/getkey.log; it holds no key or auth code)")
    s.add_argument("--dist", default=str(TOP / "dist"), help="folder with vgetkey (default: dist)")
    s.set_defaults(fn=cmd_getkey)

    s = sub.add_parser("keyguard", help="test the saved stream key, then save the monitor's key state for the key guard")
    s.add_argument("monitor", help="the monitor's address on your home network")
    s.add_argument("--creds", default="stream_credentials.json", help="the stream_credentials.json Home Assistant uses (default: %(default)s)")
    s.add_argument("--force", action="store_true", help="save the state even if the key test fails or cannot run")
    s.set_defaults(fn=cmd_keyguard)

    s = sub.add_parser("webhook-ids", help="give the two webhooks a secret name in your copies of the package and go2rtc.yaml")
    s.add_argument("files", nargs="+", help="your copies, e.g. /config/packages/vimar_doorbell.yaml /config/go2rtc.yaml")
    s.add_argument("--rotate", action="store_true", help="replace an existing secret name by a new one")
    s.set_defaults(fn=cmd_webhook_ids)

    s = sub.add_parser("status", help="show what is running on the monitor")
    s.add_argument("monitor")
    s.set_defaults(fn=cmd_status)

    a = p.parse_args()
    if not a.cmd:
        p.print_help()
        sys.exit(2)
    a.fn(a)


if __name__ == "__main__":
    main()
