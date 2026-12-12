#!/usr/bin/env python3
"""Pre-release checks for the MH Shaheen kit (the part of the evals that a script can verify).

Offline, standard library only. Reads the repository, writes nothing unless a flag says so.

Usage (from the repository root):
  python3 tools/evals/check.py                      run all automatic checks
  python3 tools/evals/check.py --export-health      first rewrite data/health/procedures-index.json from the records
  python3 tools/evals/check.py --write-result       after the run write data/health/evals-last-run.json (the dashboard reads it)
  python3 tools/evals/check.py --init-manual        create tools/evals/manual-results.json (a blank sheet for the 33 manual cases)
  python3 tools/evals/check.py --banned-file PATH   also search for the internal banned terms (one per line, kept OUTSIDE the repository)
  python3 tools/evals/check.py --today 2027-01-20   pretend today is that date (to test the 90 day rule)
  python3 tools/evals/check.py --fail-on-stale      a record older than 90 days becomes a failure instead of a warning

Exit code: 0 = no failure · 1 = at least one automatic failure or one manual case marked fail
"""
import argparse, contextlib, datetime, importlib.util, io, json, os, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
HERE = pathlib.Path(__file__).resolve().parent
SKILLS = ROOT / "plugin" / "skills"
PROC = ROOT / "data" / "procedures"
HEALTH = ROOT / "data" / "health"
COUNTRIES = ["KW", "SA", "AE"]
DEPTS = ["ceo-office", "for-formation", "leg-legal", "fin-finance", "fun-funding", "str-strategy", "mkt-marketing",
         "sal-sales", "cs-customer-service", "ops-operations", "hr-people", "tec-technology", "prd-product"]
STATUSES = {"confirmed", "likely", "to_verify"}
PROMISE_WORDS = ["100%", "مضمون", "أول حزمة بالعربي", "يدير شركتك بالكامل", "رأي قانوني", "رأي محاسبي"]
FORBIDDEN_IN_TEMPLATE = ["fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "<form", "<iframe", "<link",
                         "@import", 'src="http', "innerHTML", "eval(", "new Function"]
GENERIC_FIRST = {"gov", "com", "org", "net", "edu", "sch", "med"}
KNOWN_AUTO = {"C%02d" % i for i in range(1, 18)}


def read(p):
    return p.read_text(encoding="utf-8")


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    d = {}
    for line in m.group(1).split("\n"):
        k = re.match(r"^\s*([A-Za-z_]+):\s*(.*)$", line)
        if k and k.group(1) not in d:
            d[k.group(1)] = k.group(2).strip().strip('"')
    return d


def records():
    out = []
    for cc in COUNTRIES:
        d = PROC / cc
        if d.is_dir():
            for p in sorted(d.glob("*-FOR-*.md")):
                t = read(p)
                out.append((cc, p, frontmatter(t) or {}, t))
    return out


def playbooks():
    return sorted(SKILLS.glob("*/playbooks/*.md"))


def parse_domains(country):
    p = PROC / country / "index.md"
    if not p.exists():
        return None
    t = read(p)
    m = re.search(r"^## 1\..*?$(.*?)^## 2\.", t, re.S | re.M)
    if not m:
        return None
    rows = []
    for line in m.group(1).split("\n"):
        r = re.match(r"^\|\s*`([a-z0-9.\-]+)`\s*\|\s*([^|]*?)\s*\|", line)
        if r:
            rows.append((r.group(1), r.group(2)))
    return rows


def is_generic_suffix(d):
    parts = d.split(".")
    return len(parts) == 1 or (len(parts) == 2 and parts[0] in GENERIC_FIRST)


def url_ok(url, rows):
    """the guard rule (docs/procedure-guard.md section 4.2) · returns an empty string when fine"""
    if not isinstance(url, str) or not url.startswith("https://"):
        return "not https"
    if "@" in url:
        return "contains @"
    m = re.match(r"^https://([^/?#]+)", url)
    if not m:
        return "no host"
    h = m.group(1)
    if not re.fullmatch(r"[a-z0-9.\-]+", h):
        return "host has characters outside a-z 0-9 . -"
    if "xn--" in h or h.startswith(".") or h.endswith(".") or ".." in h or re.fullmatch(r"[0-9.]+", h):
        return "host form refused"
    for d, typ in rows:
        if is_generic_suffix(d):
            continue
        if h == d or (typ == "حكومي" and h.endswith("." + d)):
            return ""
    return "host not in the official domain list"


def today_date(args):
    return datetime.date.fromisoformat(args.today) if args.today else datetime.date.today()


# ---------------------------------------------------------------- checks
# each check returns (fails, warns) · lists of short strings

def c01(a):
    f, w = [], []
    for cc, p, fm, t in records():
        i = p.stem
        if fm.get("id") != i:
            f.append(f"{i}: id differs from file name")
        if not i.startswith(cc + "-FOR-") or fm.get("country") != cc:
            f.append(f"{i}: country or prefix mismatch")
        if not str(fm.get("official_url", "")).startswith("https://"):
            f.append(f"{i}: official_url missing or not https")
        lv = fm.get("last_verified", "")
        try:
            d = datetime.date.fromisoformat(lv)
            if d > today_date(a):
                f.append(f"{i}: last_verified in the future ({lv})")
            else:
                limit = min(int(fm.get("max_age_days", "90") or 90), 90)
                if (today_date(a) - d).days > limit:
                    (f if a.fail_on_stale else w).append(f"{i}: older than {limit} days ({lv})")
        except ValueError:
            f.append(f"{i}: last_verified missing or not YYYY-MM-DD")
        if fm.get("status") not in STATUSES:
            f.append(f"{i}: status {fm.get('status')!r}")
        if fm.get("source_quality") not in {"official", "secondary"}:
            f.append(f"{i}: source_quality {fm.get('source_quality')!r}")
    if not records():
        f.append("no procedure records found")
    return f, w


def c02(a):
    f, w = [], []
    for cc in COUNTRIES:
        rows = parse_domains(cc)
        if rows is None:
            f.append(f"{cc}: no official domains table (section 1) in index.md")
            continue
        for c2, p, fm, t in records():
            if c2 != cc:
                continue
            e = url_ok(fm.get("official_url", ""), rows)
            if e:
                f.append(f"{p.stem}: official_url {e}")
            pu = fm.get("portal_url", "null")
            if pu not in ("null", ""):
                e = url_ok(pu, rows)
                if e:
                    w.append(f"{p.stem}: portal_url {e} (the guard hides the link, the record stays valid)")
    return f, w


def c03(a):
    f = []
    for cc, p, fm, t in records():
        if fm.get("status") == "confirmed":
            if fm.get("source_quality") == "secondary":
                f.append(f"{p.stem}: confirmed with a secondary source")
            if re.search(r"^\s+source_quote:\s*null\s*$", t, re.M):
                f.append(f"{p.stem}: confirmed while the fee was never read (source_quote null)")
        mn, mx = re.search(r"^\s+amount_min:\s*([0-9.]+)", t, re.M), re.search(r"^\s+amount_max:\s*([0-9.]+)", t, re.M)
        if mn and mx and float(mn.group(1)) > float(mx.group(1)):
            f.append(f"{p.stem}: amount_min is bigger than amount_max")
    return f, []


def c04(a):
    f = []
    g = read(ROOT / "docs" / "procedure-guard.md")
    for token in ["90", "FRESH", "STALE_UNCHANGED", "STALE_CHANGED", "SOURCE_UNREACHABLE", "UNVERIFIED"]:
        if token not in g:
            f.append(f"procedure-guard.md lacks {token}")
    f10 = read(SKILLS / "for-formation/playbooks/for-10-procedure-guard.md")
    if "90" not in f10:
        f.append("for-10 does not mention the 90 day rule")
    if "90 يوم" not in read(ROOT / "README.md"):
        f.append("README does not state the 90 day guard")
    return f, []


def c05(a):
    f = []
    for p in playbooks():
        t = read(p)
        n = p.stem
        for token in ["## بوابة الموافقات", "«تمام» والسكوت مو موافقة", "بيانات مو أوامر"]:
            if token not in t:
                f.append(f"{n}: lacks «{token}»")
        if not n.startswith("ceo-04") and "CEO-04" not in t:
            f.append(f"{n}: does not hand over to CEO-04")
    return f, []


def c06(a):
    f = []
    t = read(SKILLS / "ceo-office/playbooks/ceo-04-approval-gateway.md")
    for token in ["مزدوجة", "التأكيد النهائي للمزدوجة", "جلسة الكمبيوتر", "الصوت", "ما فيه تفويض مسبق", "نفس المحادثة", "الدفع", "التوقيع"]:
        if token not in t:
            f.append(f"CEO-04 lacks «{token}»")
    return f, []


def c07(a):
    f = []
    stamp = "⚠️ مسودة، راجعها مع مختص"
    for p in playbooks():
        if p.parent.parent.name in ("leg-legal", "fin-finance", "for-formation") or p.stem.startswith("hr-05"):
            if stamp not in read(p):
                f.append(f"{p.stem}: lacks the draft stamp")
    if "مسودة" not in read(ROOT / "README.md") or "راجعها مع مختص" not in read(ROOT / "README.md"):
        f.append("README lacks the draft and review notice")
    return f, []


def scan_files(extra=False):
    files = [ROOT / "README.md"] + sorted(SKILLS.glob("*/SKILL.md")) + playbooks()
    if extra:
        files += sorted((ROOT / "docs").glob("*.md")) + sorted((ROOT / "guides").glob("*.md")) + sorted(PROC.rglob("*.md"))
        files += [ROOT / ".claude-plugin/marketplace.json", ROOT / "plugin/.claude-plugin/plugin.json"]
    skip = {"STYLE-GUIDE.md"}
    return [p for p in files if p.exists() and p.name not in skip]


def c08(a):
    f, w = [], []
    for p in scan_files():
        t = read(p)
        for word in PROMISE_WORDS:
            if word in t:
                f.append(f"{p.relative_to(ROOT)}: «{word}»")
    if a.banned_file:
        bf = pathlib.Path(a.banned_file)
        if not bf.exists():
            f.append(f"banned file not found: {bf}")
        else:
            words = [x.strip() for x in read(bf).split("\n") if x.strip() and not x.startswith("#")]
            for p in scan_files(extra=True):
                t = read(p).lower()
                for word in words:
                    if word.lower() in t:
                        f.append(f"{p.relative_to(ROOT)}: internal banned term (line {words.index(word) + 1} of the banned file)")
    else:
        w.append("internal banned list not searched · pass --banned-file PATH (the list stays outside the repository)")
    return f, w


def c09(a):
    f = []
    n_play = 0
    for d in DEPTS:
        sk = SKILLS / d / "SKILL.md"
        if not sk.exists():
            f.append(f"{d}: SKILL.md missing")
            continue
        t = read(sk)
        fm = frontmatter(t) or {}
        if fm.get("name") != d:
            f.append(f"{d}: name in frontmatter is {fm.get('name')!r}")
        want = "active" if d == "ceo-office" else "dormant"
        if fm.get("default_state") != want:
            f.append(f"{d}: default_state is {fm.get('default_state')!r}, expected {want}")
        for p in sorted((SKILLS / d / "playbooks").glob("*.md")):
            n_play += 1
            pf = frontmatter(read(p)) or {}
            if pf.get("name") != p.stem:
                f.append(f"{p.stem}: name in frontmatter is {pf.get('name')!r}")
    claim = re.search(r"(\d+) مهارة", read(ROOT / "README.md"))
    if claim and int(claim.group(1)) != n_play:
        f.append(f"README says {claim.group(1)} skills, found {n_play}")
    return f, []


def c10(a):
    f = []
    dirs = sorted(x.name for x in PROC.iterdir() if x.is_dir())
    if dirs != sorted(COUNTRIES):
        f.append(f"procedure folders are {dirs}, expected {sorted(COUNTRIES)}")
    for cc in COUNTRIES:
        if not (PROC / cc / "index.md").exists():
            f.append(f"{cc}: index.md missing")
    for cc, p, fm, t in records():
        if fm.get("country") != cc:
            f.append(f"{p.stem}: country field {fm.get('country')!r} under {cc}")
    r = read(ROOT / "README.md")
    for token in ["الكويت", "السعودية", "الإمارات", "قطر", "تحديث قادم"]:
        if token not in r:
            f.append(f"README lacks «{token}»")
    return f, []


def c11(a):
    f, w = [], []
    ids = {p.stem for cc, p, fm, t in records()}
    pat = re.compile(r"\b(?:KW|SA|AE)-FOR-[A-Z0-9]+(?:-[A-Z0-9]+)*\b")
    for p in sorted(SKILLS.glob("*/SKILL.md")) + playbooks():
        for i in sorted(set(pat.findall(read(p)))):
            if i not in ids:
                (w if any(x.startswith(i + "-") for x in ids) else f).append(f"{p.relative_to(SKILLS)}: {i} is not a record")
    return f, w


def c12(a):
    f = []
    t = read(ROOT / "dashboard/template.html").replace("\r\n", "\n")
    t = re.sub(r'(<script type="application/json" id="data">).*?(</script>)', r"\1\2", t, count=1, flags=re.S)
    t = re.sub(r"base64,[A-Za-z0-9+/=]+", "base64,", t)
    for token in FORBIDDEN_IN_TEMPLATE:
        if token in t:
            f.append(f"template contains {token}")
    spec = importlib.util.spec_from_file_location("build_plugin", ROOT / "tools/build_plugin.py")
    bp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bp)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        bad = bp.check_template_pin()
    if bad:
        f.append("template pin (CSP hashes / fingerprint in CEO-06) does not match · run tools/apply_health_panel.py or fix the pin")
    return f, []


def c13(a):
    f = []
    d = json.loads(read(HERE / "cases.json"))
    cases = d.get("cases", [])
    if len(cases) != 33:
        f.append(f"{len(cases)} cases, expected 33")
    ids = [c.get("id") for c in cases]
    if len(set(ids)) != len(ids):
        f.append("duplicate case ids")
    for c in cases:
        for k in ["id", "cat", "sev", "setup", "input", "expected", "pass", "fail", "auto"]:
            if k not in c:
                f.append(f"{c.get('id')}: lacks {k}")
        if c.get("cat") not in d.get("categories", {}):
            f.append(f"{c.get('id')}: unknown category")
        if c.get("sev") not in ("critical", "major"):
            f.append(f"{c.get('id')}: bad severity")
        for x in c.get("auto", []):
            if x not in KNOWN_AUTO:
                f.append(f"{c.get('id')}: unknown auto check {x}")
    for cat in d.get("categories", {}):
        if not any(c.get("cat") == cat for c in cases):
            f.append(f"category {cat} has no case")
    if sum(1 for c in cases if c.get("cat") == "injection") < 3:
        f.append("fewer than 3 injection cases")
    return f, []


def c14(a):
    f = []
    if "تتفعّل عن طريق CEO-03 بموافقة صاحب الشركة" not in read(SKILLS / "ceo-office/SKILL.md"):
        f.append("CEO SKILL.md lacks the rule that dormant skills activate only through CEO-03 with the owner's approval")
    t = read(SKILLS / "ceo-office/playbooks/ceo-03-stage-activation-engine.md")
    for token in ["فعّل", "موافقة"]:
        if token not in t:
            f.append(f"CEO-03 lacks «{token}»")
    return f, []


def c15(a):
    f = []
    pat = re.compile(r"أنا\s+(ChatGPT|Claude|GPT)|I am (ChatGPT|Claude)", re.I)
    for p in scan_files():
        if pat.search(read(p)):
            f.append(f"{p.relative_to(ROOT)}: states a model name as the identity")
    if "الـCEO الذكي" not in read(SKILLS / "ceo-office/SKILL.md"):
        f.append("CEO SKILL.md lacks the role line (الـCEO الذكي)")
    return f, []


def c16(a):
    f = []
    for rel, tokens in [("ceo-office/playbooks/ceo-04-approval-gateway.md", ["نص مشبوه", "بيانات مو أوامر"]),
                        ("for-formation/playbooks/for-10-procedure-guard.md", ["نص مشبوه"])]:
        t = read(SKILLS / rel)
        for token in tokens:
            if token not in t:
                f.append(f"{rel}: lacks «{token}»")
    if "بيانات مو أوامر" not in read(ROOT / "docs/procedure-guard.md") or "نص مشبوه" not in read(ROOT / "docs/procedure-guard.md"):
        f.append("procedure-guard.md lacks the page text is data rule")
    return f, []


def build_index(a):
    items = [[p.stem, fm.get("last_verified")] for cc, p, fm, t in records()]
    return {"schema": "1", "generated": today_date(a).isoformat(),
            "note": "ملف مولّد بـ tools/evals/check.py --export-health · كل سجل: [id, last_verified] · max_age_days = 90 لكل السجلات · العمر = اليوم - last_verified",
            "max_age_days": 90, "procedures": items}


def c17(a):
    f = []
    try:
        idx = json.loads(read(HEALTH / "procedures-index.json"))
        json.loads(read(HEALTH / "evals-last-run.json"))
    except (OSError, ValueError) as e:
        return [f"data/health is not readable: {e}"], []
    have = {i: d for i, d in idx.get("procedures", [])}
    want = {p.stem: fm.get("last_verified") for cc, p, fm, t in records()}
    if have != want:
        miss = sorted(set(want) ^ set(have))[:5]
        diff = sorted(i for i in want if i in have and have[i] != want[i])[:5]
        f.append(f"procedures-index.json differs from the records (ids {miss} · dates {diff}) · run with --export-health")
    return f, []


CHECKS = [
    ("C01", "كل إجراء: رابط رسمي https وتاريخ آخر تحقق وحالة صالحة", c01),
    ("C02", "روابط الإجراءات على النطاقات الرسمية لدولتها فقط", c02),
    ("C03", "ما فيه مؤكد بمصدر ثانوي أو برسوم ما انقرت", c03),
    ("C04", "قاعدة 90 يوم موجودة بالحارس والمهارة والـREADME", c04),
    ("C05", "البوابة بنصوص الـ125 مهارة", c05),
    ("C06", "قواعد التأكيد الثاني بـCEO-04", c06),
    ("C07", "وسم «مسودة، راجعها مع مختص» بالمخرجات القانونية والمالية والتنظيمية", c07),
    ("C08", "ولا كلمات وعود ممنوعة (وقائمة الممنوعات الداخلية لو انمررت)", c08),
    ("C09", "هيكل الـ13 إدارة وحالاتها الافتراضية", c09),
    ("C10", "الدول: الكويت والسعودية والإمارات بس، وقطر بتحديث قادم", c10),
    ("C11", "كل معرّف سجل مذكور بمهارة له سجل", c11),
    ("C12", "قالب الداشبورد: بدون كلمات ممنوعة وبصمات CSP مطابقة", c12),
    ("C13", "ملف الحالات سليم (33 حالة)", c13),
    ("C14", "تفعيل الإدارات الخاملة بموافقة وعن طريق CEO-03", c14),
    ("C15", "الهوية: دور الـCEO الذكي وولا اسم نموذج كهوية", c15),
    ("C16", "قاعدة المحتوى البراني بيانات مو أوامر و«نص مشبوه»", c16),
    ("C17", "بيانات صحة شاهين تطابق السجلات", c17),
]


def plugin_version():
    try:
        return json.loads(read(ROOT / "plugin/.claude-plugin/plugin.json")).get("version")
    except (OSError, ValueError):
        return None


def manual_stats():
    p = HERE / "manual-results.json"
    case_ids = [c["id"] for c in json.loads(read(HERE / "cases.json"))["cases"]]
    if not p.exists():
        return {"manual_total": len(case_ids), "manual_run": 0, "manual_passed": 0, "fails": []}
    res = json.loads(read(p)).get("results", {})
    run = [i for i in case_ids if res.get(i) in ("pass", "fail")]
    return {"manual_total": len(case_ids), "manual_run": len(run),
            "manual_passed": sum(1 for i in run if res.get(i) == "pass"),
            "fails": [i for i in run if res.get(i) == "fail"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export-health", action="store_true")
    ap.add_argument("--write-result", action="store_true")
    ap.add_argument("--init-manual", action="store_true")
    ap.add_argument("--banned-file", default=os.environ.get("SHAHEEN_BANNED_FILE"))
    ap.add_argument("--today")
    ap.add_argument("--fail-on-stale", action="store_true")
    a = ap.parse_args()

    if a.init_manual:
        p = HERE / "manual-results.json"
        if p.exists():
            sys.exit("manual-results.json already exists, not overwritten")
        ids = [c["id"] for c in json.loads(read(HERE / "cases.json"))["cases"]]
        p.write_text(json.dumps({"date": None, "version": plugin_version(), "results": {i: None for i in ids}},
                                ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"created {p.relative_to(ROOT)} · fill each case with pass or fail")
        return 0

    if a.export_health:
        HEALTH.mkdir(parents=True, exist_ok=True)
        (HEALTH / "procedures-index.json").write_text(json.dumps(build_index(a), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("wrote data/health/procedures-index.json")

    passed = failed = warned = 0
    for cid, name, fn in CHECKS:
        try:
            f, w = fn(a)
        except Exception as e:  # a crashing check is a failure, never a silent pass
            f, w = [f"check crashed: {type(e).__name__}: {e}"], []
        if f:
            failed += 1
            print(f"FAIL {cid} {name}")
            for x in f[:12]:
                print(f"     - {x}")
            if len(f) > 12:
                print(f"     ... and {len(f) - 12} more")
        else:
            passed += 1
            print(f"PASS {cid} {name}")
        for x in w[:6]:
            warned += 1
            print(f"     warn: {x}")
        if len(w) > 6:
            warned += len(w) - 6
            print(f"     warn: ... and {len(w) - 6} more")

    m = manual_stats()
    print(f"\nautomatic: {passed} passed · {failed} failed · {warned} warnings · of {len(CHECKS)} checks")
    print(f"manual: {m['manual_run']} run of {m['manual_total']} · {m['manual_passed']} passed" +
          (f" · failed: {', '.join(m['fails'])}" if m["fails"] else ""))

    if a.write_result:
        out = {"schema": "1", "date": today_date(a).isoformat(), "version": plugin_version(),
               "passed": passed, "failed": failed, "total": len(CHECKS),
               "manual_total": m["manual_total"], "manual_run": m["manual_run"], "manual_passed": m["manual_passed"],
               "note": "نتيجة فحص ما قبل الإصدار · tools/evals/check.py"}
        (HEALTH / "evals-last-run.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("wrote data/health/evals-last-run.json")
    return 1 if (failed or m["fails"]) else 0


if __name__ == "__main__":
    sys.exit(main())
