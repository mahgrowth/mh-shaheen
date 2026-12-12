#!/usr/bin/env python3
"""Add the «صحة شاهين» panel to dashboard/template.html, then re-pin the template.

Why a script: the template is protected by a Content-Security-Policy that holds the SHA-256 of its inline script
and styles, and CEO-06 pins the same CSP line and a fingerprint of the template. Any change to the inline script
changes those hashes, so the panel and the new pins have to land together or the dashboard shows nothing.

What it does (idempotent):
  1. backs up dashboard/template.html and CEO-06 to ../founder-kit-internal/backups/ (never inside plugin/ or dist/)
  2. inserts tools/evals/health-panel.js before the CEO messages block of the template script (once)
  3. recomputes the CSP hashes, rewrites the template CSP line
  4. rewrites the CSP line and the fingerprint inside CEO-06
  5. runs the same pin check as build_plugin.py · on any failure it restores both files from the backups

Usage (from the repository root):  python3 tools/apply_health_panel.py
Then:                              python3 tools/build_plugin.py
"""
import base64, contextlib, hashlib, importlib.util, io, pathlib, re, shutil, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACKUPS = ROOT.parent / "founder-kit-internal" / "backups"
STAMP = "2026-12-12"
TPL = ROOT / "dashboard" / "template.html"
CEO06 = ROOT / "plugin" / "skills" / "ceo-office" / "playbooks" / "ceo-06-dashboard.md"
SNIP = ROOT / "tools" / "evals" / "health-panel.js"
BEGIN = "health-panel"
MARK = "  /* ── رسائل الـCEO (قراءة بس) ── */"


def blocks(tpl):
    out = []
    for m in re.finditer(r"<(script|style)\b([^>]*)>(.*?)</\1>", tpl, re.S):
        if 'type="application/json"' in m.group(2):
            continue
        out.append((m.group(1), base64.b64encode(hashlib.sha256(m.group(3).encode("utf-8")).digest()).decode()))
    return out


def fingerprint(tpl):
    t = tpl.replace("\r\n", "\n")
    t = re.sub(r'(<script type="application/json" id="data">).*?(</script>)', r"\1@@DATA@@\2", t, count=1, flags=re.S)
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def back_up(p):
    BACKUPS.mkdir(parents=True, exist_ok=True)
    b = BACKUPS / f"{p.name}.bak-{STAMP}"
    if not b.exists():
        shutil.copy2(p, b)
        print(f"backup {b}")
    return b


def main():
    tpl = TPL.read_bytes().decode("utf-8")
    pb = CEO06.read_bytes().decode("utf-8")
    if "\r\n" in tpl or "\r\n" in pb:
        sys.exit("CRLF found, stop · the pins assume LF files")

    old_fp = re.search(r"لازم تطلع بالضبط: `([0-9a-f]{64})`", pb)
    pb_csp = [l for l in pb.split("\n") if l.strip().startswith('<meta http-equiv="Content-Security-Policy"')]
    if not old_fp or len(pb_csp) != 1:
        sys.exit("CEO-06 pin lines not found (fingerprint or CSP line), stop")
    old_fp, old_csp = old_fp.group(1), pb_csp[0].strip()

    if BEGIN not in tpl and fingerprint(tpl) != old_fp:
        sys.exit("template does not match the CEO-06 fingerprint before the change, stop · fix the pin first")

    b_tpl, b_pb = back_up(TPL), back_up(CEO06)

    new_tpl = tpl
    if BEGIN not in tpl:
        snippet = SNIP.read_bytes().decode("utf-8")
        if "</script" in snippet or "<script" in snippet or "<style" in snippet:
            sys.exit("snippet must not contain script or style tags, stop")
        if tpl.count(MARK) != 1:
            sys.exit("insertion marker not found exactly once, stop")
        new_tpl = tpl.replace(MARK, snippet.rstrip("\n") + "\n\n" + MARK, 1)
        print("inserted the health panel")
    else:
        print("panel already in the template, only re-pinning")

    bl = blocks(new_tpl)
    scripts = [h for t, h in bl if t == "script"]
    styles = [h for t, h in bl if t == "style"]
    if len(scripts) != 1 or len(styles) != 2:
        sys.exit(f"expected 1 inline script and 2 styles, found {len(scripts)} and {len(styles)}, stop")

    lines = new_tpl.split("\n")
    idx = [i for i, l in enumerate(lines) if "Content-Security-Policy" in l]
    if len(idx) != 1:
        sys.exit("template must have exactly one CSP line, stop")
    line = lines[idx[0]]
    line = re.sub(r"script-src(?: 'sha256-[^']+')+", "script-src " + " ".join(f"'sha256-{h}'" for h in scripts), line, count=1)
    line = re.sub(r"style-src(?: 'sha256-[^']+')+", "style-src " + " ".join(f"'sha256-{h}'" for h in styles), line, count=1)
    lines[idx[0]] = line
    new_tpl = "\n".join(lines)
    new_fp = fingerprint(new_tpl)
    new_csp = line.strip()

    new_pb = pb
    if pb.count(old_csp) != 1:
        sys.exit("old CSP line not found exactly once in CEO-06, stop")
    new_pb = new_pb.replace(old_csp, new_csp, 1).replace(old_fp, new_fp)

    TPL.write_bytes(new_tpl.encode("utf-8"))
    CEO06.write_bytes(new_pb.encode("utf-8"))

    spec = importlib.util.spec_from_file_location("build_plugin", ROOT / "tools" / "build_plugin.py")
    bp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bp)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        bad = bp.check_template_pin()
    print(buf.getvalue().strip())
    if bad:
        TPL.write_bytes(tpl.encode("utf-8"))
        CEO06.write_bytes(pb.encode("utf-8"))
        sys.exit(f"pin check failed, both files restored to their state before this run (backups also in {BACKUPS})")
    print(f"done · new fingerprint {new_fp}")
    print("next: python3 tools/build_plugin.py")


if __name__ == "__main__":
    main()
