#!/usr/bin/env python3
"""Collects public listings and writes a static page.
  python update.py [--all]     writes site/index.html and site/data.json (--all ignores the timers)"""
import argparse, csv, hashlib, io, shutil, concurrent.futures as cf, contextlib, gzip, html, json, os, re, sqlite3, ssl, sys, threading, time, traceback, urllib.error, urllib.request, urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit
import filters as rules

HOME = Path(__file__).resolve().parent
DATA = HOME / "data"; DATA.mkdir(exist_ok=True)
CFG = json.loads((HOME / "config.json").read_text())
UA = "MorningBoard/1.0 (personal reader)"
RULES_VERSION = str(int((HOME / "filters.py").stat().st_mtime))
RAW = "https://raw.githubusercontent.com/"
DAY = 86400
try:
    import certifi; SSL = ssl.create_default_context(cafile=certifi.where())
except ImportError: SSL = ssl.create_default_context()
if os.environ.get("SSL_CERT_FILE"): SSL = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])

def log(*a): print(datetime.now().strftime("%m-%d %H:%M:%S"), *a, flush=True)

# ---------- network ----------
class Gone(Exception): pass
class Blocked(Exception): pass
_gate, _gl = {}, threading.Lock()
PACE = {"boards-api.greenhouse.io": 0.3, "apply.careers.microsoft.com": 5, "www.google.com": 2, "jobs.apple.com": 1}   # seconds between requests, for hosts that limit how fast they are read

def fetch(url, body=None, timeout=30, tries=2, final=False):
    """Polite GET/POST: at most 4 at a time per host, and a host that says 'slow down' is left alone for an hour."""
    host = urlsplit(url).netloc
    with _gl: g = _gate.setdefault(host, {"sem": threading.Semaphore(4), "until": 0, "slot": 0})
    if g["until"] > time.time(): raise Blocked(host + " asked us to slow down")
    h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Accept-Encoding": "gzip"}
    data = None
    if body is not None: data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    for n in range(tries):
        try:
            if host in PACE:
                with _gl: t = g["slot"] = max(time.time(), g["slot"] + PACE[host])
                time.sleep(max(0, t - time.time()))
                if g["until"] > time.time(): raise Blocked(host + " asked us to slow down")
            with g["sem"]:
                with urllib.request.urlopen(urllib.request.Request(url, data, h), timeout=timeout, context=SSL) as r:
                    b = r.read(); enc = r.headers.get("Content-Encoding"); end = r.geturl() if final else None
                time.sleep(0.1)
            b = gzip.decompress(b) if enc == "gzip" else b
            return (b, end) if final else b
        except urllib.error.HTTPError as e:
            if e.code in (404, 410): raise Gone(url)
            wait = e.headers.get("Retry-After", "") if e.headers else ""
            if e.code == 429 and n < tries - 1 and (wait.isdigit() and int(wait) <= 90 or host == "apply.careers.microsoft.com"): time.sleep(int(wait) + 1 if wait.isdigit() else 45); continue
            if e.code == 429: g["until"] = time.time() + 3600; raise Blocked(host + " asked us to slow down")
            if e.code < 500 or n == tries - 1: raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if n == tries - 1: raise
        time.sleep(2)

def fetch_json(url, body=None): return json.loads(fetch(url, body))

# ---------- dates ----------
def iso(s):
    try: return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception: return None
def day(s, fmt="%Y-%m-%d"):
    """Portals that give only a date: use noon local time; the page shows the date without a time."""
    try: return datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).replace(hour=12).timestamp()
    except Exception: return None

# ---------- links ----------
REFS = [("greenhouse", re.compile(r"(?:job-boards|boards)\.greenhouse\.io/(?!embed)([\w-]+)/jobs/(\d+)")),
        ("lever", re.compile(r"jobs\.lever\.co/([\w.-]+)/([0-9a-f-]{36})")),
        ("ashby", re.compile(r"jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})")),
        ("workable", re.compile(r"apply\.workable\.com/(?!api/|j/)([^/?#]+)/j/(\w+)"))]
WD = re.compile(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/?#]+)(/job/[^?#]+)")
# Career sites that run on Eightfold: address -> (domain it asks for, company)
EIGHTFOLD = {"apply.careers.microsoft.com": ("microsoft.com", "Microsoft"), "explore.jobs.netflix.net": ("netflix.com", "Netflix"), "qualcomm.eightfold.ai": ("qualcomm.com", "Qualcomm"),
             "paypal.eightfold.ai": ("paypal.com", "PayPal"), "johndeere.eightfold.ai": ("johndeere.com", "John Deere"), "bostonscientific.eightfold.ai": ("bostonscientific.com", "Boston Scientific"),
             "eaton.eightfold.ai": ("eaton.com", "Eaton"), "starbucks.eightfold.ai": ("starbucks.com", "Starbucks"), "amdocs.eightfold.ai": ("amdocs.com", "Amdocs")}
EF = re.compile(r"https://([\w.-]+)/careers(?:/job/|\?(?:[^#]*&)?pid=)(\d{9,})")
ORA = re.compile(r"https://([\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/[\w-]+/sites/([^/?#]+)/(?:requisitions/preview|job)/(\d+)")
def ref_of(url):
    m = EF.match(url)
    if m and m[1] in EIGHTFOLD: return "eightfold", m[1], m[2]
    m = ORA.match(url)
    if m: return "oracle", f"{m[1]}|{m[2]}", m[3]
    for k, rx in REFS:
        m = rx.search(url)
        if m: return k, m.group(1), m.group(2)
    m = WD.search(url)
    if m: return "workday", f"{m[1]}|{m[2]}|{m[3]}", re.sub(r"/(apply|login).*$", "", m[4])
def url_key(url):
    r = ref_of(url)
    if r:
        i = r[2]
        if r[0] == "workday": i = re.sub(r"-\d{1,2}$", "", i.rsplit("_", 1)[-1])
        return f"{r[0]}:{r[1].split('|')[0]}:{i}".lower()
    m = re.search(r"amazon\.jobs/(?:\w+/)?jobs/(\d+)", url)
    if m: return "amazon:" + m[1]
    m = re.search(r"google\.com/about/careers/applications/jobs/results/(\d+)", url)
    if m: return "google:" + m[1]
    m = re.search(r"jobs\.apple\.com/[\w-]+/details/(\d+)", url)
    if m: return "apple:" + m[1]
    m = re.search(r"linkedin\.com/jobs/view/(?:.*?-)?(\d{8,})", url)
    if m: return "linkedin:" + m[1]
    p = urlsplit(url)
    keep = "&".join(sorted(x for x in p.query.split("&") if x and not re.match(r"(utm_|ref|source|src|gh_src|lever-|embed|jobPipeline|trk)", x, re.I)))
    return (p.netloc.replace("www.", "") + re.sub(r"/(apply|application)?/?$", "", p.path) + ("?" + keep if keep else "")).lower()
def clean_url(u):
    u = html.unescape(u or "").strip()
    if not re.match(r"https?://", u): return None
    if ref_of(u): u = re.sub(r"/(application|apply)/?$", "", u.split("?")[0])
    return re.sub(r"[?&]utm_[^#]*$", "", u)
def J(source, company, title, url, locations, posted, exact=False, **kw):
    return dict(source=source, company=html.unescape(company or "").strip(), title=re.sub(r"\s+", " ", html.unescape(title or "")).strip(),
                url=clean_url(url), locations=[l.strip() for l in locations if l and l.strip()], posted=posted, exact=exact, **kw)

# ---------- public new-grad feeds ----------
NAMES = {}    # (portal, board) -> company name, learned from the feeds
BOARDS = {k: {} for k in ("greenhouse", "lever", "ashby", "workable", "workday", "oracle", "eightfold")}  # board -> last time a feed mentioned it

HISTORY = []   # (company, title, link, date) for every listing the feeds remember, including closed ones
def simplify_feed(name, path, jobs=True):
    def run():
        out = []
        for x in fetch_json(RAW + path):
            t = float(x.get("date_posted") or 0); r = ref_of(x.get("url", ""))
            if r:
                NAMES[r[:2]] = x["company_name"]; BOARDS[r[0]][r[1]] = max(t, BOARDS[r[0]].get(r[1], 0))
            if jobs and t > time.time() - 300 * DAY: HISTORY.append((x["company_name"], x["title"], x.get("url") or "", t))
            if jobs and x.get("active") and x.get("is_visible", True):
                out.append(J(name, x["company_name"], x["title"], x["url"], x.get("locations") or [], t, True, sponsor_hint=x.get("sponsorship")))
        return out
    return run
def cells(line): return [c.strip() for c in re.split(r"(?<!\\)\|(?!\s*Institutional)", line.strip().strip("|"))]
def strip_md(s): return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"<[^>]+>", "", s)).replace("*", "").strip()
def speedyapply(path):
    def run():
        out = []
        for l in fetch(RAW + path).decode().splitlines():
            c = cells(l) if l.startswith("| <a") else []
            m = re.fullmatch(r"(\d+)d", c[-1]) if len(c) >= 5 else None
            u = re.search(r'href="([^"]+)"', c[-2]) if m else None
            if u: out.append(J("SpeedyApply", strip_md(c[0]), strip_md(c[1]), u[1], [strip_md(c[2])], day(datetime.fromtimestamp(time.time() - int(m[1]) * DAY).strftime("%Y-%m-%d"))))   # its salary column is an estimate, so it is not used
        return out
    return run
def jobright(path):
    def run():
        out, co = [], ""
        for l in fetch(RAW + path).decode().splitlines():
            m = re.search(r"\*\*\[([^\]]+)\]\((https://jobright\.ai/jobs/info/\w+)", l)
            if not m: continue
            c = [x.strip() for x in l.strip().strip("|").rsplit("|", 3)]
            first = re.match(r"\|\s*\*\*\[(.+?)\]\(http", l)
            if "↳" not in l[:8] and first: co = first[1]
            now = datetime.now()
            try: d = datetime.strptime(f"{c[-1]} {now.year}", "%b %d %Y")
            except ValueError: continue
            if d > now: d = d.replace(year=now.year - 1)
            out.append(J("Jobright", co, m[1], m[2], [c[-3] + (" (Remote)" if c[-2] == "Remote" else "")], day(d.strftime("%Y-%m-%d"))))
        return out
    return run
def zapply():
    out = []
    for l in fetch(RAW + "zapplyjobs/New-Grad-Software-Engineering-Positions/main/README.md").decode().splitlines():
        c = cells(l) if l.startswith("| **") else []
        m = re.fullmatch(r"(\d+)(m|h|d|w)", c[3]) if len(c) >= 6 else None
        u = re.search(r"\]\((https?://[^)\s]+)\)\s*$", c[5]) if m else None
        if u:
            t = time.time() - int(m[1]) * {"m": 60, "h": 3600, "d": DAY, "w": 7 * DAY}[m[2]]
            out.append(J("Zapply", strip_md(c[0]), strip_md(c[1]), u[1].split("?utm")[0], [strip_md(c[2])], t, m[2] in "mh"))
    return out
def amazon():
    out = []
    for q in CFG["amazon_searches"]:
        for x in fetch_json("https://www.amazon.jobs/en/search.json?" + urlencode({"base_query": q, "sort": "recent", "result_limit": 50, "normalized_country_code[]": "USA"})).get("jobs", []):
            out.append(J("Amazon Jobs", "Amazon", x["title"], "https://www.amazon.jobs" + x["job_path"], [x.get("normalized_location") or x.get("location")], day(re.sub(r"\s+", " ", x["posted_date"]), "%B %d, %Y"),
                         desc=rules.to_text("\n".join(x.get(k) or "" for k in ("description", "basic_qualifications", "preferred_qualifications")))))
    return out
def reposted(x):
    t, made = float(x.get("postedTs") or 0), float(x.get("creationTs") or 0)
    return "Reposted: first listed " + datetime.fromtimestamp(made).strftime("%b %d, %Y").replace(" 0", " ") if made and t - made > 45 * DAY else None
def eightfold_board(host, pages=6):
    """Newest US postings on an Eightfold career site."""
    dom, name = EIGHTFOLD[host]; out = {}; cut = time.time() - CFG["keep_days"] * DAY
    qs = CFG["company_searches"]
    if name == "Microsoft": k = int(DB.meta("ms_turn") or 0); DB.meta("ms_turn", k + 1); qs = [qs[0], qs[1 + k % (len(qs) - 1)]]   # two searches a run, taking turns
    for q in qs:
        for page in range(pages):
            a = {"domain": dom, "query": q, "location": "United States", "start": page * 10, "sort_by": "timestamp"}
            try: got = fetch_json(f"https://{host}/api/pcsx/search?" + urlencode(a))["data"]["positions"]
            except Blocked:
                if out: return list(out.values())      # keep what was read; the rest comes next time
                raise
            except (Gone, KeyError, urllib.error.HTTPError): got = fetch_json(f"https://{host}/api/apply/v2/jobs?" + urlencode({**a, "num": 10})).get("positions") or []
            old = 0
            for x in got:
                t = float(x.get("postedTs") or x.get("t_update") or x.get("creationTs") or 0); old += t < cut
                out[str(x["id"])] = J("Microsoft Careers" if name == "Microsoft" else "Company site", name, x.get("name") or "", f"https://{host}/careers/job/{x['id']}", x.get("standardizedLocations") or x.get("locations") or [x.get("location") or ""], t, True, ref=("eightfold", host, str(x["id"])), sponsor_hint=reposted(x))
            seen = {r[0] for r in DB.q("SELECT ukey FROM urls WHERE ukey LIKE ?", f"eightfold:{host}:%")}
            want = [f"eightfold:{host}:{x['id']}" for x in got if not rules.title_ok(x.get("name") or "")]
            if len(got) < 10 or old == len(got) or (want and all(w in seen for w in want)): break
    return list(out.values())
def eightfold_detail(host, i):
    dom, name = EIGHTFOLD[host]
    if name == "Microsoft":      # its posting page carries the full description and is one request
        u = f"https://{host}/careers/job/{i}"; d, _ = read_page(u)
        if d: return J("Microsoft Careers", name, "", u, [], 0, True, desc=d, ref=("eightfold", host, i))
    try: x = fetch_json(f"https://{host}/api/pcsx/position_details?" + urlencode({"position_id": i, "domain": dom, "hl": "en"}))["data"]
    except (KeyError, urllib.error.HTTPError): x = fetch_json(f"https://{host}/api/apply/v2/jobs/{i}?" + urlencode({"domain": dom}))
    if not x.get("name"): raise Gone(i)
    t, made = float(x.get("postedTs") or x.get("t_update") or 0), float(x.get("creationTs") or x.get("t_create") or 0)
    d = rules.to_text(x.get("jobDescription") or x.get("job_description"))
    if d and made and t - made > 45 * DAY: d += "\nReposted: first listed " + datetime.fromtimestamp(made).strftime("%b %d, %Y").replace(" 0", " ")
    return J("Microsoft Careers" if name == "Microsoft" else "Company site", name, x["name"], f"https://{host}/careers/job/{i}", x.get("standardizedLocations") or x.get("locations") or [x.get("location") or ""], t, True, desc=d, ref=("eightfold", host, i))

def oracle_board(b):
    """Newest postings on an Oracle career site (JPMorgan, Oracle, Goldman Sachs and many others)."""
    host, site = b.split("|"); out = {}
    for q in CFG["company_searches"][:2]:
        u = f'https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber={site},limit=50,keyword=%22{q.replace(" ", "%20")}%22,sortBy=POSTING_DATES_DESC'
        for it in fetch_json(u).get("items", []):
            for x in it.get("requisitionList") or []:
                locs = [x.get("PrimaryLocation") or ""] + [l.get("Name") for l in x.get("secondaryLocations") or []]
                out[str(x["Id"])] = J("Company site", NAMES.get(("oracle", b)) or host.split(".")[0], x.get("Title") or "", f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{x['Id']}", locs, day(x.get("PostedDate") or ""), ref=("oracle", b, str(x["Id"])))
    return list(out.values())
def oracle_detail(b, i):
    host, site = b.split("|")
    items = fetch_json(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id=%22{i}%22,siteNumber={site}").get("items") or []
    if not items: raise Gone(i)
    x = items[0]
    return J("Company site", NAMES.get(("oracle", b)) or host.split(".")[0], x.get("Title") or "", f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{i}", [x.get("PrimaryLocation") or ""], day(x.get("ExternalPostedStartDate") or ""),
             desc="\n".join(rules.to_text(t) for t in texts(x, r"description|qualification|responsibilit")), ref=("oracle", b, i))

def google():
    out = {}
    for q in CFG["company_searches"]:
        for level in ("EARLY", ""):      # first page of each search only, as the site's robots.txt asks
            a = {"q": f'"{q}"', "location": "United States", "sort_by": "date", **({"target_level": level} if level else {})}
            h = fetch("https://www.google.com/about/careers/applications/jobs/results?" + urlencode(a)).decode("utf-8", "replace")
            m = re.search(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel", h, re.S)
            if not m: raise RuntimeError("Google changed its results page")
            for x in json.loads(m[1])[0] or []:
                d = "\n".join(rules.to_text(x[k][1]) for k in (10, 3, 4, 15, 18) if len(x) > k and isinstance(x[k], list) and len(x[k]) > 1 and isinstance(x[k][1], str))
                out[x[0]] = J("Google Careers", x[7] or "Google", x[1], f"https://www.google.com/about/careers/applications/jobs/results/{x[0]}", [l[0] for l in x[9] or []], x[12][0], True, desc=d)
    return list(out.values())

def apple():
    out = {}; cut = time.time() - CFG["keep_days"] * DAY
    for q in CFG["company_searches"]:
        for page in range(1, 4):
            h = fetch("https://jobs.apple.com/en-us/search?" + urlencode({"search": q, "sort": "newest", "location": "united-states-USA", "page": page})).decode("utf-8", "replace")
            m = re.search(r'__staticRouterHydrationData\s*=\s*JSON\.parse\(("(?:[^"\\]|\\.)*")\)', h)
            if not m: raise RuntimeError("Apple changed its results page")
            got = json.loads(json.loads(m[1]))["loaderData"]["search"]["searchResults"]
            for x in got:
                locs = [", ".join(v for v in (l.get("name"), l.get("countryName")) if v) for l in x.get("locations") or []]
                out[x["positionId"]] = J("Apple Jobs", "Apple", x["postingTitle"].replace("\uf8ff", ""), f"https://jobs.apple.com/en-us/details/{x['id']}", locs, iso(x["postDateInGMT"]), True)
            if not got or iso(got[-1]["postDateInGMT"]) < cut: break
    return list(out.values())

FEEDS = {"Microsoft Careers": lambda: eightfold_board("apply.careers.microsoft.com"), "Google Careers": google, "Apple Jobs": apple,
         "Simplify new-grad list": simplify_feed("Simplify", "SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"),
         "Simplify internship list (finds company boards only)": simplify_feed("Simplify", "SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json", False),
         "vanshb03 New-Grad-2027 list": simplify_feed("New-Grad-2027", "vanshb03/New-Grad-2027/dev/.github/scripts/listings.json"),
         "SpeedyApply software list": speedyapply("speedyapply/2027-SWE-College-Jobs/main/NEW_GRAD_USA.md"),
         "SpeedyApply AI list": speedyapply("speedyapply/2027-AI-College-Jobs/main/NEW_GRAD_USA.md"),
         "Jobright software list": jobright("jobright-ai/2026-Software-Engineer-New-Grad/master/README.md"),
         "Jobright data list": jobright("jobright-ai/2026-Data-Analysis-New-Grad/master/README.md"),
         "Zapply software list": zapply, "Amazon Jobs": amazon}

# ---------- company boards ----------
def gh_job(b, x):
    d = rules.to_text(x["content"]) if x.get("content") else None
    return J("Greenhouse", NAMES.get(("greenhouse", b)) or x.get("company_name") or b, x["title"], x["absolute_url"], [(x.get("location") or {}).get("name", "")],
             iso(x.get("first_published") or x.get("updated_at") or ""), True, desc=d, ref=("greenhouse", b, str(x["id"])))
def lever_job(b, x):
    c = x.get("categories") or {}
    d = "\n".join([x.get("descriptionPlain") or ""] + [rules.to_text(l.get("text", "") + "\n" + l.get("content", "")) for l in x.get("lists") or []] + [x.get("additionalPlain") or ""])
    sr = x.get("salaryRange") or {}
    return J("Lever", NAMES.get(("lever", b)) or b, x["text"], x["hostedUrl"], c.get("allLocations") or [c.get("location")], (x.get("createdAt") or 0) / 1000, True,
             desc=rules.to_text(d), ref=("lever", b, x["id"]), salary_text=f"{sr['min']} - {sr['max']}" if sr.get("min") and sr.get("max") and sr.get("currency") == "USD" else None)
def ashby_job(b, x):
    a = ((x.get("address") or {}).get("postalAddress") or {})
    locs = [", ".join(v for v in (x.get("location"), a.get("addressCountry")) if v)] + [s.get("location") for s in x.get("secondaryLocations") or []]
    s = (x.get("compensation") or {}).get("scrapeableCompensationSalarySummary") or ""
    return J("Ashby", NAMES.get(("ashby", b)) or b, x["title"], x["jobUrl"], locs, iso(x.get("publishedAt") or ""), True, desc=rules.to_text(x.get("descriptionPlain") or x.get("descriptionHtml")),
             ref=("ashby", b, x["id"]), salary_text=s if "$" in s else None)
def workable_job(b, x):
    return J("Workable", NAMES.get(("workable", b)) or b, x["title"], x.get("url") or f"https://apply.workable.com/{b}/j/{x['shortcode']}/", [", ".join(v for v in (x.get("city"), x.get("state"), x.get("country")) if v)],
             day(x.get("published_on") or x.get("created_at") or ""), desc=rules.to_text(x.get("description")), ref=("workable", b, x["shortcode"]))
def board(portal, b):
    """All open jobs on one company board."""
    if portal == "greenhouse": return [gh_job(b, x) for x in fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{b}/jobs")["jobs"]]
    if portal == "lever": return [lever_job(b, x) for x in fetch_json(f"https://api.lever.co/v0/postings/{b}?mode=json")]
    if portal == "ashby": return [ashby_job(b, x) for x in fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{b}?includeCompensation=true")["jobs"] if x.get("isListed", True)]
    if portal == "workable": return [workable_job(b, x) for x in fetch_json(f"https://apply.workable.com/api/v1/widget/accounts/{b}?details=true")["jobs"]]
def wd_base(b): t, w, s = b.split("|"); return f"https://{t}.{w}.myworkdayjobs.com", t, s
def workday_board(b, queries=None):
    base, t, s = wd_base(b); out = {}
    for q in queries or CFG["workday_searches"]:
        for x in fetch_json(f"{base}/wday/cxs/{t}/{s}/jobs", {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": q}).get("jobPostings", []):
            p, m = x.get("externalPath"), re.search(r"(\d+)(\+?) Days? Ago", x.get("postedOn") or "", re.I)
            n = 0 if "Today" in (x.get("postedOn") or "") else 1 if "Yesterday" in (x.get("postedOn") or "") else (int(m[1]) if m and not m[2] else 31)
            if p: out[p] = J("Workday", NAMES.get(("workday", b)) or t, x.get("title", ""), f"{base}/{s}{p}", [x.get("locationsText") or ""], day(datetime.fromtimestamp(time.time() - n * DAY).strftime("%Y-%m-%d")), ref=("workday", b, p))
    return list(out.values())

def detail(ref):
    """Read one posting. Raises Gone when it has been taken down."""
    portal, b, i = ref
    if portal == "greenhouse": return gh_job(b, fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{b}/jobs/{i}"))
    if portal == "lever": return lever_job(b, fetch_json(f"https://api.lever.co/v0/postings/{b}/{i}"))
    if portal == "workday":
        base, t, s = wd_base(b); x = fetch_json(f"{base}/wday/cxs/{t}/{s}{i}")["jobPostingInfo"]
        if x.get("posted") is False or x.get("canApply") is False: raise Gone(i)
        c = (x.get("country") or {}).get("descriptor", "")
        return J("Workday", NAMES.get(("workday", b)) or t, x["title"], x.get("externalUrl") or f"{base}/{s}{i}", [f"{l}, {c}" for l in [x.get("location")] + (x.get("additionalLocations") or []) if l], day(x.get("startDate") or ""),
                 desc=rules.to_text(x.get("jobDescription")), ref=ref)
    if portal == "eightfold": return eightfold_detail(b, i)
    if portal == "oracle": return oracle_detail(b, i)
    for j in board(portal, b):
        if j["ref"][2].lower() == i.lower(): return j
    raise Gone(i)

# ---------- storage ----------
class Store:
    def __init__(self, path):
        self.lock = threading.RLock(); self.db = sqlite3.connect(path, check_same_thread=False); self.db.row_factory = sqlite3.Row
        self.db.executescript("""PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, jkey TEXT UNIQUE, company TEXT, title TEXT, url TEXT, locations TEXT, posted REAL, exact INT, first_seen REAL, last_seen REAL,
          source TEXT, sources TEXT, ref TEXT, descr TEXT, tried REAL DEFAULT 0, checked REAL DEFAULT 0, live INT, salary_text TEXT, hint TEXT, verdict TEXT, status TEXT DEFAULT '', status_at REAL);
        CREATE TABLE IF NOT EXISTS urls(ukey TEXT PRIMARY KEY, job INT, url TEXT);
        CREATE TABLE IF NOT EXISTS sources(name TEXT PRIMARY KEY, ok INT, at REAL, count INT, note TEXT);
        CREATE TABLE IF NOT EXISTS history(k TEXT PRIMARY KEY, first REAL);
        CREATE TABLE IF NOT EXISTS more(portal TEXT, name TEXT, checked REAL DEFAULT 0, hits INT DEFAULT 0, dead INT DEFAULT 0, PRIMARY KEY(portal,name));
        CREATE TABLE IF NOT EXISTS looked(job INTEGER PRIMARY KEY, at REAL);
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);""")
        if "dated" not in {r[1] for r in self.db.execute("PRAGMA table_info(jobs)")}: self.db.execute("ALTER TABLE jobs ADD COLUMN dated INT")   # 1: the posting's own page gave its date, 0: it gave none
    @contextlib.contextmanager
    def tx(self):
        with self.lock, self.db: yield self.db
    def q(self, sql, *a):
        with self.lock: return self.db.execute(sql, a).fetchall()
    def health(self, name, ok, count, note=""):
        with self.tx() as c: c.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?,?,?)", (name, int(ok), time.time(), count, note[:300]))
    def meta(self, k, v=None):
        if v is None: r = self.q("SELECT v FROM meta WHERE k=?", k); return r[0][0] if r else None
        with self.tx() as c: c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, str(v)))
DB = None
PAGE = hashlib.sha1((HOME / "page.html").read_bytes()).hexdigest()[:10]
DIRECT = ("eightfold:", "google:", "apple:", "amazon:")   # these reuse one title for many different jobs, so each job number is its own entry
RANK = {"Microsoft Careers": 0, "Google Careers": 0, "Apple Jobs": 0, "Company site": 0,  # lower wins when the same job comes from two places
    "Greenhouse": 0, "Lever": 0, "Ashby": 0, "Workday": 0, "Workable": 0, "Amazon Jobs": 0, "Simplify": 1, "New-Grad-2027": 2, "SpeedyApply": 1, "Zapply": 1, "Indeed": 4, "LinkedIn": 5, "Jobright": 6}

def hist_key(company, title, url):
    """What counts as 'the same job' for spotting reposts: company and title, or the job number at firms that reuse titles."""
    k = url_key(url); return k if k.startswith(DIRECT) else rules.norm_company(company) + "|" + rules.norm_title(title)
def note(c, k, t): c.execute("INSERT INTO history VALUES(?,?) ON CONFLICT(k) DO UPDATE SET first=min(first,excluded.first)", (k, t))
def note_feeds():
    """Remember when each job was first listed, once a day."""
    today = time.strftime("%Y-%m-%d")
    if HISTORY and DB.meta("history_day") != today:
        with DB.tx() as c:
            for co, t, u, at in HISTORY:
                if not rules.title_ok(t): note(c, hist_key(co, t, u), at)
        DB.meta("history_day", today); rejudge_all(True)

def judge(row):
    j = dict(company=row["company"], title=row["title"], locations=json.loads(row["locations"]), desc=row["descr"], salary_text=row["salary_text"], sponsor_hint=row["hint"])
    h = DB.q("SELECT first FROM history WHERE k=?", hist_key(row["company"], row["title"], row["url"]))
    if h and 14 * DAY < row["posted"] - h[0][0] < 300 * DAY: j["first_listed"] = h[0][0]
    v = rules.assess(j, CFG); v["rv"] = RULES_VERSION; return json.dumps(v)

# Lists show reposts as new. TikTok's job numbers and Jobright's links carry the date the job was first created.
def created(url):
    m = re.search(r"(?:lifeattiktok\.com|(?:careers|jobs)\.(?:tiktok|bytedance)\.com)/(?:\w+/)*?(\d{19})\b", url or "")
    t = int(m[1]) >> 32 if m else None
    if not m:
        m = re.search(r"jobright\.ai/jobs/info/([0-9a-f]{8})[0-9a-f]{16}\b", url or ""); t = int(m[1], 16) if m else None
    return t if t and 1.5e9 < t <= time.time() else None
def true_date(j):
    """TikTok and ByteDance keep relisting the same jobs, so their first date is the posting date. Elsewhere an old job relisted is labelled a repost."""
    t = created(j["url"])
    if not t or not j["posted"] or t > j["posted"] - 2 * DAY: return
    if rules.norm_company(j["company"]) in ("tiktok", "bytedance"): j["posted"] = t; j["exact"] = False
    elif t < j["posted"] - 14 * DAY: d = datetime.fromtimestamp(t); j["sponsor_hint"] = f"Reposted: first listed {d:%b} {d.day}, {d.year}"

def keep_first(old, new, exact):
    """A posting already seen with an earlier date keeps it, even if the site later shows a newer one."""
    new = min(new, time.time())
    return dict(posted=old, exact=0) if old and old < new - 2 * DAY else dict(posted=new, exact=int(exact))

def short(l): return re.sub(r",? *(United States( of America)?|USA|US)$", "", l).lower()

def ingest(jobs):
    """Store new jobs, folding repeats (same link, or same company and title) into one entry."""
    now, new, cut = time.time(), 0, time.time() - CFG["keep_days"] * DAY
    with DB.tx() as c:
        for j in jobs:
            if not (j["url"] and j["company"] and j["title"] and j["posted"]) or rules.title_ok(j["title"]): continue
            j["posted"] = min(j["posted"], now); true_date(j)
            if rules.us_check(j["locations"]) != "foreign": note(c, hist_key(j["company"], j["title"], j["url"]), j["posted"])
            if j["posted"] < cut: continue
            uk, jk = url_key(j["url"]), rules.norm_company(j["company"]) + "|" + rules.norm_title(j["title"])
            hit = c.execute("SELECT job FROM urls WHERE ukey=?", (uk,)).fetchone()
            row = c.execute("SELECT * FROM jobs WHERE id=?", (hit[0],)).fetchone() if hit else c.execute("SELECT * FROM jobs WHERE jkey=? OR substr(jkey,1,?)=? ORDER BY jkey LIMIT 1", (jk, len(jk) + 1, jk + "|")).fetchone()
            if not hit and uk.startswith(DIRECT):
                row = c.execute("SELECT * FROM jobs WHERE jkey=?", (jk,)).fetchone()
                if row is not None and url_key(row["url"]).startswith(DIRECT): row = None
                if row is None: jk += "|" + uk.split(":")[-1]
            ref = j.get("ref") or ref_of(j["url"])
            if row is None:
                if rules.us_check(j["locations"]) == "foreign": continue
                st = ""
                i = c.execute("INSERT INTO jobs(jkey,company,title,url,locations,posted,exact,first_seen,last_seen,source,sources,ref,descr,salary_text,hint,live,status,status_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (jk, j["company"], j["title"], j["url"], json.dumps(j["locations"]), j["posted"], int(j["exact"]), now, now, j["source"], json.dumps([j["source"]]), json.dumps(ref) if ref else None, j.get("desc") or None, j.get("salary_text"), j.get("sponsor_hint"),
                     1 if j.get("desc") else None, st, now if st else None)).lastrowid
                new += 1
            else:
                i = row["id"]; up = {"last_seen": now}
                locs = json.loads(row["locations"]); seen = {short(l) for l in locs}; more = [l for l in j["locations"] if short(l) not in seen]
                if more and rules.us_check(more) != "foreign": up["locations"] = json.dumps((locs + more)[:12])
                srcs = json.loads(row["sources"])
                if j["source"] not in srcs: up["sources"] = json.dumps(srcs + [j["source"]])
                closed_before = row["live"] == 0 and not hit and ref is not None and RANK.get(j["source"], 3) == 0
                if closed_before or (row["live"] != 0 and RANK.get(j["source"], 3) < RANK.get(row["source"], 3)):   # the employer's own posting wins
                    up.update(url=j["url"], source=j["source"], ref=json.dumps(ref) if ref else None, live=None, tried=0, **keep_first(row["posted"] if hit else 0, j["posted"], j["exact"]))
                    if j.get("desc"): up["descr"] = j["desc"]
                elif j["exact"] and not row["exact"] and abs(j["posted"] - row["posted"]) < 2 * DAY: up.update(posted=j["posted"], exact=1)
                if j.get("desc") and not row["descr"]: up["descr"] = j["desc"]
                if (j.get("sponsor_hint") or "").startswith("Reposted"): up["hint"] = j["sponsor_hint"]
                if j.get("desc") and up.get("live", row["live"]) is None: up["live"] = 1
                if j.get("salary_text") and not row["salary_text"]: up["salary_text"] = j["salary_text"]
                c.execute("UPDATE jobs SET " + ",".join(k + "=?" for k in up) + " WHERE id=?", (*up.values(), i))
            c.execute("INSERT OR IGNORE INTO urls VALUES(?,?,?)", (uk, i, j["url"]))
            r = c.execute("SELECT * FROM jobs WHERE id=?", (i,)).fetchone()
            c.execute("UPDATE jobs SET verdict=? WHERE id=?", (judge(r), i))
    return new

def rejudge_all(force=False):
    with DB.tx() as c:
        for r in c.execute("SELECT * FROM jobs").fetchall():
            if force or json.loads(r["verdict"] or "{}").get("rv") != RULES_VERSION: c.execute("UPDATE jobs SET verdict=? WHERE id=?", (judge(r), r["id"]))
def prune():
    with DB.tx() as c:
        c.execute("DELETE FROM jobs WHERE status='' AND posted<?", (time.time() - 60 * DAY,)); c.execute("DELETE FROM urls WHERE job NOT IN (SELECT id FROM jobs)")

# ---------- passes ----------
STATE = {"phase": "Starting", "last": 0, "next": 0}
def run_feeds():
    STATE["phase"] = "Checking new-grad lists"; new = 0
    def one(n):
        try: return n, FEEDS[n](), None
        except Exception as e: return n, [], e
    with cf.ThreadPoolExecutor(6) as ex: res = list(ex.map(one, FEEDS))
    for n, jobs, e in res:
        if e: DB.health(n, False, 0, str(e))
        else: new += ingest(jobs); DB.health(n, True, len(jobs))
    return new

def pick_boards(portal):
    b = dict(BOARDS[portal])
    if portal == "eightfold": return [h for h in EIGHTFOLD if "microsoft" not in h]   # Microsoft is checked every run
    for x in CFG["extra_boards"].get(portal, []): b[x] = time.time()
    have = {n.lower() for n in b}
    for r in DB.q("SELECT name FROM more WHERE portal=? AND hits>0", portal):
        if r[0].lower() not in have: b[r[0]] = 1
    names = sorted(b, key=b.get, reverse=True)[:CFG["max_company_boards_per_portal"] + 3000]
    skipped = set(json.loads(DB.meta("skipped:" + portal) or "[]"))   # not reached last time, so they go first
    return sorted(names, key=lambda n: n not in skipped)

def load_more():
    """Two public lists, together about 20,000 company boards. The first has only boards known to be live, so it goes first."""
    rows = [r for r in csv.DictReader(io.StringIO(fetch(RAW + "storesignalhq/ats-job-boards/main/boards.csv").decode())) if r["ats"] in CFG["extra_boards_per_run"]]
    for r in rows:
        if r["company_name"]: NAMES.setdefault((r["ats"], r["slug"]), r["company_name"])
    today = time.strftime("%Y-%m-%d")
    if DB.meta("more_day") == today: return
    with DB.tx() as c: c.executemany("INSERT OR IGNORE INTO more(portal,name) VALUES(?,?)", [(r["ats"], r["slug"]) for r in rows])
    for p in ("greenhouse", "ashby", "lever"):
        names = [n for n in fetch_json(f"{RAW}Feashliaa/job-board-aggregator/main/data/{p}_companies.json") if isinstance(n, str) and re.fullmatch(r"[\w.%-]+", n)]
        with DB.tx() as c: c.executemany("INSERT OR IGNORE INTO more(portal,name,checked) VALUES(?,?,1)", [(p, n) for n in names])
    DB.meta("more_day", today)
def run_more():
    """Work through the big list a slice at a time. Boards with a fitting recent job join the hourly check."""
    try: load_more()
    except Exception as e: DB.health("More company boards", False, 0, str(e)); return 0
    new = 0; t0 = time.time()
    for portal, size in CFG["extra_boards_per_run"].items():
        if DB.q("SELECT count(*) FROM more WHERE portal=? AND checked=0", portal)[0][0]: size *= 3      # catch up on the first pass
        known = {n.lower() for n in BOARDS[portal]}
        rows = DB.q("SELECT name FROM more WHERE portal=? AND hits=0 AND (dead=0 OR checked<?) ORDER BY checked LIMIT ?", portal, time.time() - 30 * DAY, size + len(known))
        names = [r[0] for r in rows if r[0].lower() not in known][:size]
        def one(n):
            try: return n, board(portal, n)
            except Gone: return n, "dead"
            except Blocked: return n, "blocked"
            except Exception: return n, "error"
        with cf.ThreadPoolExecutor(6) as ex:
            for n, jobs in ex.map(one, names):
                if jobs == "blocked": continue
                hits = 0
                if isinstance(jobs, list):
                    hits = sum(1 for j in jobs if j["posted"] and j["posted"] > time.time() - 60 * DAY and not rules.title_ok(j["title"]) and rules.us_check(j["locations"]) == "us")
                    try: new += ingest(jobs)
                    except Exception: log("ingest", portal, n, traceback.format_exc())
                with DB.tx() as c: c.execute("UPDATE more SET checked=?, hits=?, dead=? WHERE portal=? AND name=?", (time.time(), hits, int(jobs == "dead"), portal, n))
    a = DB.q("SELECT count(*), sum(checked>1), sum(hits>0), sum(checked>?) FROM more", time.time() - DAY)[0]
    DB.health("More company boards", True, a[2] or 0, f"{a[1] or 0:,} of {a[0]:,} boards looked at so far, {a[3] or 0:,} in the last day; {a[2] or 0:,} with fitting jobs now checked hourly")
    log(f"more boards: {time.time() - t0:.0f}s, {new} new"); return new

PORTAL_NAMES = {"oracle": "Oracle-hosted", "eightfold": "Eightfold-hosted"}
def run_boards(portals):
    new = 0
    for portal in portals:
        names = pick_boards(portal); STATE["phase"] = f"Checking {len(names):,} company boards on {portal.title()}"
        ok = bad = found = 0; last = ""; skipped = []
        fn = workday_board if portal == "workday" else oracle_board if portal == "oracle" else eightfold_board if portal == "eightfold" else (lambda b, p=portal: board(p, b))
        with cf.ThreadPoolExecutor(8) as ex:
            futs = {ex.submit(fn, b): b for b in names}
            for f in cf.as_completed(futs):
                b = futs.pop(f)
                try: jobs = f.result()
                except Gone: continue      # company closed or moved its board
                except Blocked: skipped.append(b); continue
                except Exception as e: bad += 1; last = str(e); continue
                ok += 1; found += len(jobs)
                try: new += ingest(jobs)
                except Exception: log("ingest", portal, b, traceback.format_exc())
                if portal not in ("workday", "oracle", "eightfold"): mark_closed(portal, b, {j["ref"][2].lower() for j in jobs})
        DB.meta("skipped:" + portal, json.dumps(skipped))
        good = ok > 0 and bad <= ok
        DB.health(PORTAL_NAMES.get(portal, portal.title()) + " company boards", good, found, f"{ok:,} boards read" + (f", {bad:,} failed ({last})" if bad else "") + (f", {len(skipped):,} left for the next round (the site limits speed)" if skipped else ""))
    return new

def mark_closed(portal, b, ids):
    with DB.tx() as c:
        for r in c.execute("SELECT id,ref,live FROM jobs WHERE ref LIKE ?", (json.dumps([portal, b])[:-1] + ",%",)).fetchall():
            live = int(json.loads(r["ref"])[2].lower() in ids)
            c.execute("UPDATE jobs SET live=?, checked=? WHERE id=?", (live, time.time(), r["id"]))

def run_details():
    """Open each promising posting: read the description, confirm it is still up. Re-check daily."""
    now = time.time()
    rows = [r for r in DB.q("SELECT * FROM jobs WHERE ref IS NOT NULL AND (live IS NULL OR live=1) AND posted>? AND status!='hidden' ORDER BY posted DESC", now - CFG["keep_days"] * DAY)
            if ((not r["descr"] or r["live"] is None) and r["tried"] < now - 600) or (r["descr"] and max(r["tried"], r["checked"], r["first_seen"]) < now - DAY)]
    rows = [r for r in rows if r["descr"] is None or json.loads(r["verdict"])["bucket"] != "filtered"]
    if rows: STATE["phase"] = f"Reading {len(rows):,} job descriptions"
    missed = []
    def one(r):
        up = {"tried": time.time()}
        try:
            j = detail(json.loads(r["ref"])); up.update(live=1, checked=time.time(), descr=j["desc"] or r["descr"])
            if j["posted"]: up.update(keep_first(r["posted"], j["posted"], j["exact"]), dated=1)
            if j["locations"]: up["locations"] = json.dumps(j["locations"])
            if j.get("salary_text"): up["salary_text"] = j["salary_text"]
        except Gone: up.update(live=0, checked=time.time())
        except Blocked as e: missed.append(str(e)); return      # not read, so try again next run
        except Exception as e: missed.append(f"{json.loads(r['ref'])[0]} {type(e).__name__} {getattr(e, 'code', '')}")
        with DB.tx() as c:
            if up.get("posted"): note(c, hist_key(r["company"], r["title"], r["url"]), up["posted"])
            c.execute("UPDATE jobs SET " + ",".join(k + "=?" for k in up) + " WHERE id=?", (*up.values(), r["id"]))
            c.execute("UPDATE jobs SET verdict=? WHERE id=?", (judge(c.execute("SELECT * FROM jobs WHERE id=?", (r["id"],)).fetchone()), r["id"]))
    with cf.ThreadPoolExecutor(8) as ex: list(ex.map(one, rows))
    for m in sorted(set(missed)): log("description", m, missed.count(m))

# Postings on other sites: read the page itself, if the site's robots.txt allows it.
NO_READ = ("jobright.ai", "linkedin.com", "indeed.com", "glassdoor.com", "ziprecruiter.com")   # ask visitors to prove they are human, or forbid scripts
SHORT = ("go.vansh.nyc",)
_robots, _rl = {}, threading.Lock()
def allowed(url):
    u = urlsplit(url); base = f"{u.scheme}://{u.netloc}"
    with _rl: known = _robots.get(base)
    if known is None:
        known = urllib.robotparser.RobotFileParser()
        try: known.parse(fetch(base + "/robots.txt", timeout=15, tries=1).decode("utf-8", "replace").splitlines())
        except Gone: known.parse([])
        except urllib.error.HTTPError as e: known.parse(["User-agent: *", "Disallow: /"] if e.code in (401, 403) else [])
        with _rl: _robots[base] = known
    return known.can_fetch("MorningBoard", url)

def texts(x, rx):
    """All text stored under matching names, anywhere in a JSON answer."""
    if isinstance(x, dict): return [t for k, v in x.items() for t in ([v] if isinstance(v, str) and re.search(rx, k, re.I) else texts(v, rx))]
    return [t for v in x for t in texts(v, rx)] if isinstance(x, list) else []

def page_text(h):
    """The description from a posting's page: its structured job data if present, otherwise the visible text."""
    def jobs(x):
        if isinstance(x, list): return [j for v in x for j in jobs(v)]
        if not isinstance(x, dict): return []
        return ([x] if "JobPosting" in str(x.get("@type")) else []) + jobs(x.get("@graph", []))
    for m in re.findall(r"(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>", h):
        try: found = jobs(json.loads(m.strip(), strict=False))
        except ValueError: continue
        t = "\n".join(rules.to_text(v) for j in found for v in texts(j, r"^(description|qualifications|responsibilities|skills|experienceRequirements|educationRequirements)$"))
        if len(t) > 300: return t
    h = re.sub(r"(?is)<!--.*?-->|<(script|style|noscript|nav|header|footer|svg|form)\b.*?</\1>", " ", h)
    return rules.to_text(h)

_dates = {}      # address -> the posting date its page states
def page_date(h):
    found = [iso(d) or day(d) for m in re.findall(r"(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>", h) for d in re.findall(r'"datePosted"\s*:\s*"([^"]{8,40})"', m)]
    found += [iso(d) or day(d) for d in re.findall(r"""(?i)itemprop=["']datePosted["'][^>]*content=["']([^"']{8,40})["']""", h)]
    found = [t for t in found if t and 1.4e9 < t < time.time() + DAY]
    return min(found) if found else None

def read_page(url):
    """Returns (description, final address). The description is None when it could not be read."""
    host = urlsplit(url).netloc.lower()
    if any(host == n or host.endswith("." + n) for n in NO_READ) or not allowed(url): return None, url
    m = re.match(r"(https://[\w-]+\.bamboohr\.com)/(?:careers|jobs)/(\d+)", url)
    o = re.match(r"(https://[\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/\w+(?:-\w+)?/sites/([^/]+)/(?:requisitions/preview|job)/(\d+)", url)
    api = f"{m[1]}/careers/{m[2]}/detail" if m else f'{o[1]}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id=%22{o[3]}%22,siteNumber={o[2]}' if o else None
    if api:
        if not allowed(api): return None, url
        d = "\n".join(rules.to_text(t) for t in texts(fetch_json(api), r"description|qualification|responsibilit|requirement|summary"))
    else:
        b, end = fetch(url, final=True); end = clean_url(end) or url
        if end != url and url_key(end) != url_key(url) and (ref_of(end) or re.search(r"\.(bamboohr|oraclecloud)\.com/", end)): return None, end   # a redirect to a site we can read directly
        url = end; h = b.decode("utf-8", "replace"); _dates[url] = page_date(h); d = page_text(h) if allowed(end) else ""
        m = "//jobs.apple.com/" in url and re.search(r'__staticRouterHydrationData\s*=\s*JSON\.parse\(("(?:[^"\\]|\\.)*")\)', h)
        if m: d = "\n".join(rules.to_text(t) for t in texts(json.loads(json.loads(m[1]))["loaderData"].get("jobDetails"), r"^(jobSummary|description|responsibilities|(minimum|preferred|key|education)\w*(Qualifications|Experience)?|postingSupplement\w*)$"))
    real = len(d) > 500 and len(re.findall(r"(?i)responsibilit|qualification|requirement|experience|degree|skills", d)) >= 3
    return (d[:40000] if real else None), url

def run_pages():
    now = time.time()
    rows = DB.q("SELECT * FROM jobs WHERE ref IS NULL AND (descr IS NULL OR dated IS NULL) AND (live IS NULL OR live=1) AND tried<? AND posted>? ORDER BY descr IS NOT NULL, tried, posted DESC", now - DAY / 2, now - CFG["keep_days"] * DAY)
    rows = [r for r in rows if json.loads(r["verdict"])["bucket"] != "filtered" and not any(n in r["url"] for n in NO_READ)][:200]
    tally = {}
    def one(r):
        up = {"tried": time.time()}; how = "unread"
        try:
            d, end = read_page(r["url"])
            if not d and end != r["url"]:
                ref = ref_of(end)
                if ref: up["ref"] = json.dumps(ref); up["tried"] = 0; how = "moved to a company board"
                else: d, end = read_page(end)
            if d: up.update(descr=d, live=1, checked=time.time()); how = "read"
            t = _dates.get(end)
            if d or r["descr"]:
                up["dated"] = int(bool(t) and t < r["posted"] + 3 * DAY)
                if t and t < r["posted"] - 2 * DAY: up.update(posted=t, exact=0)
            if end != r["url"] and (ref_of(end) or urlsplit(r["url"]).netloc in SHORT): up["url"] = end
        except Gone: up.update(live=0, checked=time.time()); how = "closed"
        except Blocked: return
        except Exception as e: how = f"failed ({type(e).__name__} {getattr(e, 'code', '')})"
        with DB.tx() as c:
            tally.setdefault(".".join(urlsplit(r["url"]).netloc.split(".")[-2:]), []).append(how)
            c.execute("UPDATE jobs SET " + ",".join(k + "=?" for k in up) + " WHERE id=?", (*up.values(), r["id"]))
            c.execute("UPDATE jobs SET verdict=? WHERE id=?", (judge(c.execute("SELECT * FROM jobs WHERE id=?", (r["id"],)).fetchone()), r["id"]))
    with cf.ThreadPoolExecutor(8) as ex: list(ex.map(one, rows))
    for h, v in sorted(tally.items(), key=lambda x: -len(x[1])): log("page", h, {k: v.count(k) for k in set(v)})

# Some lists link only to their own page or to a bare application form. Look for the same job on the employer's own site.
COMMON = {"new", "grad", "grads", "graduate", "college", "entry", "level", "early", "career", "university", "start", "bs", "ms"}
def words(t):
    t = re.sub(r"(?i)\s*job details /.*$", "", t); t = re.sub(r"\b202\d\b|[()\[\]]", " ", t)
    return frozenset(rules.norm_title(t).split()) - COMMON
def company_keys(c):
    s = re.sub(r"[^a-z0-9]", "", c.lower())
    return {k for k in (s, re.sub(r"(inc|llc|corp|corporation|ltd)$", "", s), rules.norm_company(re.sub(r"[-_.]", " ", c))) if len(k) > 2}
def tiktok(title):
    q = urllib.request.Request("https://api.lifeattiktok.com/api/v1/public/supplier/search/job/posts", json.dumps(dict(recruitment_id_list=[], job_category_id_list=[], subject_id_list=[], location_code_list=[], keyword=title, limit=40, offset=0)).encode(),
                               {"User-Agent": UA, "Content-Type": "application/json", "website-path": "tiktok"})
    with urllib.request.urlopen(q, timeout=30, context=SSL) as r: d = json.loads(r.read())
    time.sleep(0.5)
    return [J("TikTok Careers", "TikTok", x["title"], f"https://lifeattiktok.com/search/{x['id']}", [(x.get("city_info") or {}).get("en_name") or ""], created(f"https://lifeattiktok.com/search/{x['id']}"), True, desc="\n".join(rules.to_text(x.get(k)) for k in ("description", "requirement") if x.get(k)))
            for x in (d.get("data") or {}).get("job_post_list") or []]

def run_originals():
    now = time.time()
    rows = [r for r in DB.q("SELECT * FROM jobs WHERE descr IS NULL AND (live IS NULL OR live=1) AND posted>? AND id NOT IN (SELECT job FROM looked WHERE at>?) ORDER BY posted DESC", now - CFG["keep_days"] * DAY, now - DAY / 2) if json.loads(r["verdict"])["bucket"] != "filtered"][:250]
    index, cache, tally = {}, {}, {}
    for (p, b), n in list(NAMES.items()):
        for k in company_keys(n): index.setdefault(k, set()).add((p, b))
    for r in DB.q("SELECT portal,name FROM more WHERE dead=0"):
        for k in company_keys(r["name"]): index.setdefault(k, set()).add((r["portal"], r["name"]))
    def listed(p, b, title):
        k = (p, b, title if p == "workday" else "")
        if k not in cache: cache[k] = workday_board(b, [re.sub(r"[^\w+#]+", " ", title)]) if p == "workday" else board(p, b)
        return cache[k]
    def find(r):
        locs = json.loads(r["locations"]); w = words(r["title"]); keys = company_keys(r["company"])
        m = re.search(r"greenhouse\.io/embed/job_app\?|[?&]gh_jid=", r["url"]); m = m and re.search(r"[?&](?:token|gh_jid)=(\d+)", r["url"])
        spots = sorted({x for k in keys for x in index.get(k, ()) if x[0] in ("greenhouse", "ashby", "lever", "workable", "workday")})[:6]
        if m:
            f = re.search(r"[?&]for=([\w-]+)", r["url"])
            for b in dict.fromkeys(([f[1]] if f else []) + [b for p, b in spots if p == "greenhouse"] + sorted(keys, key=len)):
                try: return detail(("greenhouse", b, m[1]))
                except Gone: continue
        near = lambda j: any(len(c) > 2 and c in " ".join(j["locations"]).lower() for c in (l.split(",")[0].split("(")[0].strip().lower() for l in locs) if c not in ("united states", "usa"))
        for p, b in ([("tiktok", "")] if keys & {"tiktok"} else spots):
            try: found = tiktok(re.sub(r"\s+", " ", r["title"])) if p == "tiktok" else listed(p, b, r["title"])
            except (Gone, Blocked): continue
            except Exception as e: tally[f"{p} {type(e).__name__} {getattr(e, 'code', '')}"] = tally.get(f"{p} {type(e).__name__} {getattr(e, 'code', '')}", 0) + 1; continue
            same = [j for j in found if j["url"] and words(j["title"]) == w and rules.us_check(j["locations"]) != "foreign"]
            hit = next((j for j in same if near(j)), same[0] if len(same) == 1 and len(w) > 2 and p != "tiktok" else None)
            if hit: return hit if hit.get("desc") else detail(hit["ref"])
    def one(r):
        try: j = find(r)
        except (Gone, Blocked): j = None
        except Exception as e: j = None; tally[type(e).__name__] = tally.get(type(e).__name__, 0) + 1
        with DB.tx() as c:
            c.execute("INSERT OR REPLACE INTO looked VALUES(?,?)", (r["id"], time.time()))
            if not j or not j.get("desc"): return
            tally["found"] = tally.get("found", 0) + 1; uk = url_key(j["url"])
            own = c.execute("SELECT job FROM urls WHERE ukey=? AND job IN (SELECT id FROM jobs)", (uk,)).fetchone()
            if own and own[0] != r["id"]:      # already listed from the employer's site, so keep one entry
                c.execute("UPDATE urls SET job=? WHERE job=?", (own[0], r["id"])); c.execute("DELETE FROM jobs WHERE id=?", (r["id"],)); tally["merged"] = tally.get("merged", 0) + 1; return
            up = dict(url=j["url"], descr=j["desc"], live=1, checked=time.time(), ref=json.dumps(j["ref"]) if j.get("ref") else None, source=j["source"], sources=json.dumps([j["source"]] + [x for x in json.loads(r["sources"]) if x != j["source"]]))
            if j["posted"]: up.update(keep_first(r["posted"], j["posted"], j["exact"]), dated=1)
            if j.get("salary_text"): up["salary_text"] = j["salary_text"]
            c.execute("UPDATE jobs SET " + ",".join(k + "=?" for k in up) + " WHERE id=?", (*up.values(), r["id"]))
            c.execute("INSERT OR REPLACE INTO urls VALUES(?,?,?)", (uk, r["id"], j["url"]))
            c.execute("UPDATE jobs SET verdict=? WHERE id=?", (judge(c.execute("SELECT * FROM jobs WHERE id=?", (r["id"],)).fetchone()), r["id"]))
    with cf.ThreadPoolExecutor(6) as ex: list(ex.map(one, rows))
    log(f"originals: looked for {len(rows)}", tally, f"{time.time() - now:.0f}s")

def doc_id(r): return hashlib.sha1(r["jkey"].encode()).hexdigest()[:14]
def write_docs(site):
    """One small text file per listed job, opened by the page when the description is asked for."""
    d = site / "d"; d.mkdir(exist_ok=True)
    for r in DB.q("SELECT jkey,descr,verdict FROM jobs WHERE descr IS NOT NULL AND posted>?", time.time() - CFG["keep_days"] * DAY):
        if json.loads(r["verdict"] or "{}").get("bucket") != "filtered": (d / (doc_id(r) + ".txt")).write_text(r["descr"])

def cycle(force=False):
    now = time.time(); due = lambda k, m: force or now - float(DB.meta(k) or 0) >= CFG[m] * 60
    n = run_feeds(); note_feeds(); run_pages(); run_details()
    if due("boards3", "minutes_between_company_board_checks"):
        n += run_boards(["greenhouse", "ashby", "lever", "workable", "oracle", "eightfold"]); run_details(); DB.meta("boards3", now)
    if due("workday2", "minutes_between_workday_checks"): n += run_boards(["workday"]); run_details(); DB.meta("workday2", now)
    n += run_more(); run_details(); run_originals()
    prune(); STATE.update(phase="", last=time.time()); log(f"pass finished, {n} new"); return n

# ---------- page ----------
def dated(r):
    """Whether the employer's own site gave the posting date, rather than only a job list."""
    return bool(r["dated"] or RANK.get(r["source"], 3) == 0 or r["source"] == "TikTok Careers" or "lifeattiktok.com" in r["url"] or (r["ref"] and r["descr"] and r["checked"]))
def jobs_json():
    out, links = [], {}
    for u in DB.q("SELECT job,url FROM urls"): links.setdefault(u["job"], []).append(u["url"])
    for r in DB.q("SELECT * FROM jobs WHERE posted>?", time.time() - CFG["keep_days"] * DAY):
        v = json.loads(r["verdict"] or "{}")
        out.append({**{k: r[k] for k in ("id", "company", "title", "url", "posted", "exact", "first_seen", "source", "live", "checked")}, "key": r["jkey"], "dated": dated(r), "doc": doc_id(r) if r["descr"] and v.get("bucket") != "filtered" else None, "locations": json.loads(r["locations"]), "sources": json.loads(r["sources"]), "read": bool(r["descr"]), "others": [u for u in links.get(r["id"], []) if u != r["url"]][:8],
                    **{k: v.get(k) for k in ("track", "bucket", "reason", "flags", "score", "parts", "have", "gaps", "sponsor", "quote", "salary", "reposted", "big")}})
    out.sort(key=lambda j: (-j["posted"], -j["first_seen"]))
    return {"jobs": out, "sources": [dict(r) for r in DB.q("SELECT * FROM sources ORDER BY name")], "now": time.time(), "page": PAGE}

def main():
    global DB
    a = argparse.ArgumentParser(); a.add_argument("--all", action="store_true"); a = a.parse_args()
    DB = Store(DATA / "jobs.db")
    if not DB.meta("split_direct"):   # undo earlier merging of different jobs that share a title
        with DB.tx() as c: c.execute("DELETE FROM urls WHERE (ukey LIKE 'amazon:%' OR ukey LIKE 'eightfold:%' OR ukey LIKE '%microsoft.com%') AND url NOT IN (SELECT url FROM jobs)")
        DB.meta("split_direct", 1)
    if not DB.meta("fixed_amazon"):   # put back public Amazon links that had been swapped for an employee-only address
        with DB.tx() as c:
            seen = {url_key(r["url"]) for r in c.execute("SELECT url FROM jobs WHERE url LIKE '%amazon.jobs/%' AND url NOT LIKE '%atoz.amazon%'")}
            for r in c.execute("SELECT id,url FROM jobs WHERE url LIKE '%atoz.amazon%'").fetchall():
                n = re.search(r"/job/(\d+)", r["url"])
                if not n or "amazon:" + n[1] in seen: c.execute("DELETE FROM jobs WHERE id=?", (r["id"],)); continue
                seen.add("amazon:" + n[1]); c.execute("UPDATE jobs SET url=? WHERE id=?", (f"https://www.amazon.jobs/en/jobs/{n[1]}", r["id"])); c.execute("INSERT OR REPLACE INTO urls VALUES(?,?,?)", ("amazon:" + n[1], r["id"], f"https://www.amazon.jobs/en/jobs/{n[1]}"))
            c.execute("DELETE FROM urls WHERE job NOT IN (SELECT id FROM jobs)")
            c.execute("UPDATE jobs SET live=0 WHERE live IS NULL AND checked>0 AND ref IS NOT NULL")   # re-listed by a list after closing
        DB.meta("fixed_amazon", 1)
    with DB.tx() as c:      # one entry per posting, even if two slipped in
        seen = {}
        for r in c.execute("SELECT id,url FROM jobs ORDER BY id").fetchall():
            k = url_key(r["url"])
            if k in seen: c.execute("UPDATE urls SET job=? WHERE job=?", (seen[k], r["id"])); c.execute("DELETE FROM jobs WHERE id=?", (r["id"],))
            else: seen[k] = r["id"]; c.execute("INSERT OR REPLACE INTO urls VALUES(?,?,?)", (k, r["id"], r["url"]))
    with DB.tx() as c:      # jobs stored before their real date was known
        links = {}
        for u in c.execute("SELECT job,url FROM urls").fetchall(): links.setdefault(u["job"], []).append(u["url"])
        for r in c.execute("SELECT id,company,url,posted FROM jobs").fetchall():
            if rules.norm_company(r["company"]) not in ("tiktok", "bytedance"): continue
            t = min([x for x in map(created, [r["url"]] + links.get(r["id"], [])) if x] or [r["posted"]])
            if t < r["posted"] - 2 * DAY: c.execute("UPDATE jobs SET posted=?, exact=0 WHERE id=?", (t, r["id"]))
    rejudge_all(); cycle(force=a.all)
    site = HOME / "site"; site.mkdir(exist_ok=True); d = jobs_json()
    write_docs(site); (site / "data.json").write_text(json.dumps(d, separators=(",", ":"))); (site / "index.html").write_text((HOME / "page.html").read_text().replace("__PAGE__", PAGE))
    DB.db.execute("PRAGMA wal_checkpoint(TRUNCATE)"); DB.db.close()
    for r in d["sources"]: print("OK  " if r["ok"] else "FAIL", r["name"], r["count"], r["note"])
    print(len(d["jobs"]), "jobs written")
    if not any(r["ok"] for r in d["sources"]): sys.exit("Every source failed")   # keeps the last good site online
if __name__ == "__main__": main()
