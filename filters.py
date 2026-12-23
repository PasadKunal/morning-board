"""Screening and scoring. No network code here."""
import datetime, html, re

TARGET = re.compile(r"""\b(software\s+(development\s+)?(engineer|developer)|software\s+engineering|sde|swe|mts|
 member\s+of\s+technical\s+staff|(back[\s-]?end|full[\s-]?stack|platform|web|api|cloud|infrastructure|java|python)\s+(software\s+)?(engineer|developer)|product\s+(software\s+)?engineer|applications?\s+developer|
 (gen(erative)?\s*)?ai(/ml)?\s+(software\s+|platform\s+|application\s+|solutions\s+)?(engineer|developer)|(llm|nlp|mlops|ml|machine\s+learning|deep\s+learning|applied\s+ai|forward\s+deployed)\s+(software\s+|platform\s+)?(engineer|developer|scientist)|
 ml/ai\s+engineer|applied\s+scientist|data\s+(engineer|scientist|analyst|science|analytics)|analytics\s+engineer|(business\s+intelligence|bi)\s+(analyst|engineer|developer)|(product|business\s+data)\s+analyst|
 (new|university|college)\s+grad(uate)?\b.*\b(engineer|developer|scientist|technology|software))\b""", re.I | re.X)
SENIOR = re.compile(r"\b(senior|sr\.?|staff|lead|principal|manager|mgr|director|head|vp|vice president|architect|distinguished|fellow|expert|experienced|mid[\s-]?level|ii|iii|iv|v|l[4-9]|[2-9])\b(?!\s*start)", re.I)
INTERN = re.compile(r"\b(intern|interns|internship|co-?op|apprentice(ship)?|part[\s-]?time|contract(or)?|temporary|fellowship|working student|trainee)\b", re.I)
NONFIT = [(re.compile(p, re.I), w) for p, w in [
 (r"\b(\.net|c#|asp\.net)", "C#/.NET role"), (r"\bsalesforce\b", "Salesforce role"),
 (r"\b(android|kotlin|ios|swift)\b", "Mobile role"), (r"\b(embedded|firmware|rtos|fpga|rtl|asic|verification|hardware|mechanical|electrical|silicon|physical design)\b", "Embedded or hardware role"),
 (r"\b(game|gameplay|unreal|unity)\b", "Game development role"), (r"\b(golang|go) (engineer|developer)\b", "Go-only role"),
 (r"\bsales engineer|solutions? consult|account executive|recruiter\b", "Not a hands-on engineering role"),
 (r"\bph\.?d\b", "PhD role"), (r"\b(annotat|labell?er|ai trainer|tutor)", "Annotation or tutoring work"),
]]
NEWGRAD = re.compile(r"\b(new[\s-]?(college[\s-]?)?grad(uate)?s?|university grad(uate)?s?|college grad(uate)?|recent grad(uate)?s?|early[\s-]?career|campus hire|entry[\s-]?level|graduate (software|engineer|program|rotation)|class of 2027|2027 (start|grad|university|new|graduate)|engineer graduate|scientist graduate)\b", re.I)
LEVEL1 = re.compile(r"\b(junior|jr\.?|associate|i|1|entry|early)\b", re.I)

H1B = set("""amazon google microsoft meta apple nvidia netflix salesforce oracle ibm intel adobe cisco qualcomm uber lyft airbnb doordash stripe databricks snowflake palantir
openai anthropic bytedance tiktok linkedin twitch tesla paypal ebay visa mastercard intuit workday servicenow vmware broadcom amd micron marvell synopsys cadence
bloomberg jpmorgan goldman citadel jpmorganchase citi citigroup blackrock fidelity walmart target cloudflare datadog mongodb confluent elastic twilio okta dropbox pinterest snap snapchat reddit
robinhood coinbase plaid block square affirm brex ramp roblox figma notion asana atlassian splunk zoom docusign box yelp instacart waymo zoox cruise nuro verkada samsara rubrik
nutanix cohesity purestorage arista juniper hpe dell accenture deloitte cognizant infosys tcs wipro capgemini epam scale cohere perplexity glean harvey wayfair chewy expedia booking
zillow redfin opentable etsy shopify spotify discord duolingo grammarly quora hudson janestreet twosigma optiver akuna imc drw jump cvs optum unitedhealth cigna moderna""".split())

DEFENSE = ("boozallen", "leidos", "peraton", "lockheed", "northrop", "raytheon", "rtx", "generaldynamics", "gdit", "l3harris", "caci", "saic", "bae", "mitre", "anduril", "spacex", "boeing", "mantech", "parsons", "johnshopkinsapplied", "jhuapl", "smx", "auriaspace", "trex", "spatialfront", "draper", "sandia", "amentum", "kbr", "serco", "shieldai")

# Large, well-known employers: their reposts are kept (and labeled). Everyone else's go to Filtered out.
BIG = H1B | set("""tesla att verizon tmobile comcast disney nike boeing ge geaerospace honeywell siemens bosch ford gm generalmotors toyota pepsico johnsonjohnson pfizer merck abbvie amgen
 wellsfargo bankofamerica morganstanley usbank pnc capitalone americanexpress discover charlesschwab schwab bny bnymellon statestreet travelers progressive allstate geico libertymutual statefarm metlife prudential
 kpmg pwc ey mckinsey bcg bain costco homedepot lowes bestbuy kroger fedex ups delta unitedairlines marriott hilton humana elevance kaiserpermanente hp hewlettpackardenterprise samsung sony lg asml appliedmaterials
 lamresearch kla microntechnology texasinstruments ti analogdevices arm netapp westerndigital seagate motorola ericsson nokia sap autodesk crowdstrike paloalto paloaltonetworks fortinet zscaler github gitlab
 thomsonreuters nasdaq moodys spglobal msci factset morningstar chanel loreal unilever nestle procter proctergamble cocacola caterpillar johndeere deere paramount warnerbros nbcuniversal spacex xai""".split())
def is_big(nc): return any(nc == k or (len(k) > 4 and nc.startswith(k)) for k in BIG)

PROFILE = {  # canonical skill -> pattern
 "Python": r"\bpython\b", "Java": r"\bjava\b", "SQL": r"\bsql\b", "TypeScript": r"\btypescript\b", "JavaScript": r"\bjavascript\b", "C++": r"\bc\+\+", "Scala": r"\bscala\b", "R": r"\bR\b(?=[,/ ]+(python|sql|and|or|sas|studio)|\))",
 "Spring Boot": r"\bspring( boot)?\b", "FastAPI": r"\bfastapi\b", "Node.js": r"\bnode(\.?js)?\b", "REST APIs": r"\b(rest(ful)?|apis?)\b", "GraphQL": r"\bgraphql\b", "Microservices": r"\bmicro-?services?\b", "Distributed systems": r"\bdistributed (systems?|computing)\b",
 "LangChain/LangGraph": r"\blang(chain|graph)\b", "RAG": r"\brag\b|retrieval[- ]augmented", "Agents": r"\b(ai |llm |multi-?)?agent(s|ic)\b", "LLMs": r"\bllms?\b|large language model", "Prompt engineering": r"\bprompt(ing| engineering)", "Fine-tuning": r"\bfine-?tun|\blora\b", "Model evaluation": r"\bmodel evaluation|\bevals?\b",
 "PyTorch": r"\bpytorch\b", "scikit-learn": r"\bscikit|\bsklearn\b", "XGBoost": r"\bxgboost\b", "Hugging Face": r"\bhugging ?face\b", "MLflow/MLOps": r"\bmlflow\b|\bmlops\b", "Machine learning": r"\bmachine learning\b", "NLP": r"\bnlp\b|natural language processing", "Deep learning": r"\bdeep learning\b",
 "Kafka": r"\bkafka\b", "Flink": r"\bflink\b", "Spark": r"\bspark\b", "Airflow": r"\bairflow\b", "Delta Lake": r"\bdelta lake\b|lakehouse", "ETL": r"\be[tl][tl]\b|data pipelines?",
 "PostgreSQL": r"\bpostgres(ql)?\b", "MySQL": r"\bmysql\b", "MongoDB": r"\bmongo(db)?\b", "Redis": r"\bredis\b",
 "AWS": r"\baws\b|amazon web services", "Docker": r"\bdocker\b|containers?\b", "Kubernetes": r"\bkubernetes\b|\bk8s\b", "CI/CD": r"\bci/?cd\b|github actions", "OpenTelemetry/Grafana": r"\bopentelemetry\b|\bgrafana\b|observability",
 "Pandas/NumPy": r"\bpandas\b|\bnumpy\b", "Tableau": r"\btableau\b", "Power BI": r"\bpower ?bi\b", "A/B testing": r"\ba/b test|experimentation", "Statistics": r"\bstatistic(s|al)\b|hypothesis test", "Dashboards": r"\bdashboards?\b", "Linux/Git": r"\blinux\b|\bgit\b", "Data structures": r"\bdata structures\b|\balgorithms\b",
}
GAPS = {"Go": r"\bgolang\b|\bGo\b(?=[,/)]| or | and )", "Snowflake": r"\bsnowflake\b", "dbt": r"\bdbt\b", "AWS Lambda/DynamoDB": r"\blambda\b|\bdynamodb\b", "Angular/Vue": r"\bangular\b|\bvue(\.?js)?\b", "C#/.NET": r"\bc#|\.net\b", "Ray": r"\bRay\b", "vLLM": r"\bvllm\b",
 "React": r"\breact(\.?js)?\b", "Rust": r"\brust\b", "Azure": r"\bazure\b", "GCP": r"\bgcp\b|google cloud", "Terraform": r"\bterraform\b", "TensorFlow": r"\btensorflow\b", "JAX": r"\bjax\b", "BigQuery": r"\bbigquery\b", "Redshift": r"\bredshift\b", "Databricks": r"\bdatabricks\b", "Looker": r"\blooker\b", "SAS": r"\bSAS\b", "Ruby": r"\bruby\b", "PHP frameworks": r"\bsymfony\b", "Kotlin/Swift": r"\bkotlin\b|\bswift\b", "CUDA": r"\bcuda\b"}
CASED = {"R", "Go", "Ray", "SAS"}
_c = lambda d: {k: re.compile(p, 0 if k in CASED else re.I) for k, p in d.items()}
PROFILE, GAPS = _c(PROFILE), _c(GAPS)
TOPICS = [re.compile(p, re.I) for p in (r"\bapis?\b|back-?end|services", r"distributed|scalab|high[- ]availab|low[- ]latency", r"\bllm|\brag\b|agentic|generative", r"pipeline|\betl\b|streaming|ingest", r"deploy|production|\bci/?cd\b", r"dashboard|reporting|\bkpi|visuali[sz]", r"experiment|a/b test|statistical", r"model (training|serving|development)|train(ing)? models|machine learning")]

STATES = "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming|District of Columbia"
ABBR = "AL|AK|AZ|AR|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC"
US_WORD = re.compile(r"\b(United States|USA|U\.S\.A?\.?|US)\b|\bUS-")
US_STATE = re.compile(rf"\b({STATES})\b|(?:^|[\s,(/-])({ABBR})(?=$|[\s,)/;-])")
US_CA = re.compile(r"(?:^|[\s,(/-])CA(?=$|[\s,)/;-])")
US_CITY = re.compile(r"\b(San Francisco|SF|Bay Area|New York|NYC|Seattle|Boston|Chicago|Austin|Los Angeles|San Jose|San Diego|Palo Alto|Mountain View|Sunnyvale|Santa Clara|Menlo Park|Redwood City|San Mateo|Denver|Boulder|Atlanta|Dallas|Houston|Miami|Philadelphia|Pittsburgh|Brooklyn|Manhattan|Silicon Valley|Bellevue|Redmond|Irvine|Raleigh|Charlotte|Nashville|Phoenix|Detroit|Minneapolis|Salt Lake City|Jersey City|Plano|Foster City|South San Francisco|Santa Monica|Cupertino|Oakland|Berkeley|Hoboken)\b", re.I)
F_COUNTRY = re.compile(r"\b(Canada|(?<!New )Mexico|Brazil|Argentina|Colombia|Chile|Peru|Costa Rica|United Kingdom|UK|England|Scotland|Ireland|France|Germany|Spain|Portugal|Italy|Netherlands|Belgium|Switzerland|Austria|Sweden|Norway|Denmark|Finland|Poland|Czech(ia| Republic)|Romania|Hungary|Bulgaria|Serbia|Croatia|Greece|Turkey|T[üu]rkiye|Ukraine|Estonia|Latvia|Lithuania|Israel|UAE|United Arab Emirates|Saudi Arabia|Qatar|Egypt|Nigeria|Kenya|South Africa|India|Pakistan|Bangladesh|Sri Lanka|China|Hong Kong|Taiwan|Japan|South Korea|Korea|Singapore|Malaysia|Thailand|Vietnam|Philippines|Indonesia|Australia|New Zealand|EMEA|APAC|LATAM|Europe|Ontario|Quebec|Qu[ée]bec|British Columbia|Alberta|Luxembourg|Cyprus|Armenia|Uruguay|Slovakia|Slovenia|Lebanon|Dominican Republic|Ecuador|Guatemala|Panama|Jordan|Morocco|Tunisia|Ghana|Nepal|Kazakhstan|Georgia, Tbilisi|Malta|Iceland|Moldova|Belarus|Russia|Karnataka|Maharashtra|Telangana|Tamil Nadu)\b", re.I)
F_CITY = re.compile(r"\b(London|Paris|Dublin|Berlin|Munich|M[üu]nchen|Hamburg|Amsterdam|Madrid|Barcelona|Lisbon|Milan|Rome|Zurich|Z[üu]rich|Geneva|Vienna|Stockholm|Copenhagen|Oslo|Helsinki|Warsaw|Krak[oó]w|Prague|Budapest|Bucharest|Belgrade|Sofia|Athens|Istanbul|Tel[- ]Aviv|Dubai|Abu Dhabi|Cairo|Bangalore|Bengaluru|Hyderabad|Pune|Mumbai|Chennai|Gurgaon|Gurugram|Noida|Delhi|Beijing|Shanghai|Shenzhen|Hangzhou|Taipei|Tokyo|Osaka|Seoul|Kuala Lumpur|Bangkok|Hanoi|Ho Chi Minh|Manila|Jakarta|Sydney|Melbourne|Brisbane|Auckland|Toronto|Vancouver|Montr[ée]al|Ottawa|Calgary|Waterloo|S[ãa]o Paulo|Buenos Aires|Bogot[áa]|Mexico City|Guadalajara|Manchester|Edinburgh|Cambridge|Bristol|Belfast|Cork|Vilnius|Kaunas|Riga|Tallinn|Wroc[łl]aw|Gda[nń]sk|Porto|Bratislava|Ko[sš]ice|Brno|Beirut|Cluj|Riyadh|Doha|Lagos|Nairobi|Cape Town|Johannesburg|Medell[ií]n|Santiago|Lima|Monterrey|Kolkata|Ahmedabad|Kochi|Coimbatore|Frankfurt|Stuttgart|Cologne|Leeds|Glasgow|Rotterdam|Eindhoven|Antwerp|Brussels|Lyon|Toulouse|Valencia|M[áa]laga)\b", re.I)

def loc_class(loc):
    if US_WORD.search(loc): return "us"
    if F_COUNTRY.search(loc): return "foreign"
    if re.search(r"(?i:remote|hybrid)\W+(MX|BR|GB|AU|SG|PL|RO|ES|PT|FR|IE|NL|SE|CH|JP|KR|PH|CR|AR|CL)\b", loc): return "foreign"
    if US_STATE.search(loc): return "us"
    if US_CA.search(loc) and not re.search(r"Toronto|Vancouver|Montr|Ottawa|Calgary|Waterloo|\b(ON|BC|QC|AB)\b", loc): return "us"   # Dublin, CA is in California
    if F_CITY.search(loc): return "foreign"
    if US_CA.search(loc) or US_CITY.search(loc): return "us"
    return "unclear"

def us_check(locs):
    c = [loc_class(l) for l in locs if l]
    if "us" in c: return "us"
    if "foreign" in c: return "foreign"
    return "unclear"

def to_text(h):
    if not h: return ""
    h = html.unescape(h) if "&lt;" in h else h
    h = re.sub(r"(?i)<li\b[^>]*>", "\n\u2022 ", h)
    h = re.sub(r"(?i)<(br|/p|/li|/h\d|/div|/ul|/tr)[^>]*>", "\n", h)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h)).replace("\xa0", " ").replace("’", "'").replace("–", "-").replace("—", "-")
    return re.sub(r"\u2022\s*\n\s*", "\u2022 ", re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", t))).strip()

def title_ok(title):
    """Cheap first pass, applied before anything is fetched. Returns a reason to drop, or None."""
    if not TARGET.search(title): return "Not a target title"
    t = re.sub(r"\b20\d\d\b", "", title)
    if INTERN.search(t): return "Internship, contract or temporary"
    if SENIOR.search(re.sub(r"\(.*?\)", " ", t)): return "Senior or mid-level title"
    for rx, why in NONFIT:
        if rx.search(title): return why
    if re.search(r"\b202[0-6]\b", title) and "2027" not in title: return "Class of 2026 or earlier"
    return None

NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10}
YEARS = re.compile(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight|ten)\s*(?:\(\d+\)\s*)?(\+|-|to|or more)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b", re.I)

PREF = r"prefer|nice[- ]to[- ]have|bonus|\ba plus\b|ideally|desired|good to have|stand out|extra credit"
def min_years(text):
    """The least experience asked for. Anything under a 'Preferred' heading, or marked preferred itself, does not count."""
    vals, pref = [], False
    for line in re.split(r"\n|(?<=[a-z)])\. ", text):
        low = line.lower().strip(" *:-\t\u2022")
        if low and len(low) < 70 and not re.search(r"\d", low):      # a heading
            if re.search(PREF, low): pref = True
            elif re.search(r"requir|minimum|basic|must have|qualif|responsib|what you|who you|you have|about|skills|education|experience|benefit|compensation", low): pref = False
        if pref or ("experience" not in low and "year" not in low): continue
        if re.search(PREF, re.sub(r"\(.*?\)", " ", low)) or re.search(r"years old|years of age|for (over|more than)|founded|vest|401|pto|vacation|in business", low): continue
        for m in YEARS.finditer(line):
            tail = line[m.end():m.end() + 70].lower()
            if not re.search(r"experience|exp\b|professional|industry|work|develop|build|program|hands|proficien|understanding|knowledge|coding|engineer", tail + low[max(0, m.start() - 40):m.start()]): continue
            v = m.group(1).lower(); vals.append(NUM.get(v) if v in NUM else int(v))
    vals = [v for v in vals if v is not None and v < 16]
    return min(vals) if vals else None

def salary(text, given=None):
    if given:
        n = [float(x.replace(",", "")) * (1000 if k else 1) for x, k in re.findall(r"([\d,]+(?:\.\d+)?)\s*([kK])?", given) if x.strip(",")]
        n = [x for x in n if 20000 <= x <= 900000]
        if n: return min(n), max(n)
    for m in re.finditer(r"\$\s?(\d{2,3}(?:,\d{3})(?:\.\d\d)?|\d{2,3}(?:\.\d+)?\s?[kK])\s*(?:USD|per year|/yr|annually)?\s*(?:-|to|and)+\s*(?:USD\s*)?\$?\s?(\d{2,3}(?:,\d{3})(?:\.\d\d)?|\d{2,3}(?:\.\d+)?\s?[kK])", text):
        n = [float(g.lower().replace(",", "").replace("k", "").strip()) * (1000 if "k" in g.lower() else 1) for g in m.groups()]
        if all(30000 <= x <= 900000 for x in n) and n[0] <= n[1]: return n[0], n[1]
    return None

def _find(rx, text):
    m = re.search(rx, text, re.I)
    if not m: return None
    a = max(text.rfind("\n", 0, m.start()), text.rfind(". ", 0, m.start())) + 1
    ends = [e for e in (text.find("\n", m.end()), text.find(". ", m.end())) if e >= 0]
    return text[a:min(ends) if ends else len(text)].strip(" .\n")[:260]

CITIZEN = r"(must be|requires?|required to be|only|limited to)[^.\n]{0,40}\b(u\.?s\.?|united states|american) citizens?\b(?![^.\n]{0,30}\b(or|and)\b[^.\n]{0,40}(visa|authori))|\b(u\.?s\.?|united states) citizenship( is)?( a)? (required|requirement|mandatory)|requires?[^.\n]{0,20}(u\.?s\.?|united states) citizenship|must be (a |an )?(u\.?s\.?|united states) persons?\b|(u\.?s\.?|united states) persons? (status )?(is |are )?(required|only)"
CLEAR = r"(active|current|must|require[sd]?|obtain|eligib\w+|possess|ability to|maintain)[^.\n]{0,60}\b(security clearance|secret clearance|top secret|ts/sci|public trust clearance|polygraph)|\b(ts/sci|top secret)\b|\bPublic Trust (clearance|position|investigation)"
CLEAR_NEG = r"(no|not|without)[^.\n]{0,30}clearance[^.\n]{0,20}|clearance (is )?not required"
NO_OPT = r"(\bno\b|\bnot\b|unable|cannot|can't|exclud\w+|ineligible)[^.\n]{0,90}\b(opt|cpt|stem[- ]opt|f-?1)\b"
NO_SPON = r"(\bnot\b|unable|cannot|can't|won't|\bno\b|doesn't|don't|isn't)[^.\n]{0,70}\bsponsor|without[^.\n]{0,50}sponsor|sponsorship (is |will )?(not|un)\s?\w*|(now or in the future)[^.\n]{0,40}sponsor[^.\n]{0,30}(not|ineligible)"
SPON = r"(visa|h-?1b|immigration)[^.\n]{0,40}(sponsorship)?[^.\n]{0,15}(is )?(available|offered|provided|supported)|we (do |can |will |are able to )?sponsor|(offer|provide)s?[^.\n]{0,25}(visa|h-?1b|immigration)[^.\n]{0,15}(sponsor|support)|will sponsor|sponsorship available"
EARLY_START = r"(start(ing|s)?( date)?|begin(ning)?|available( to start)?|join us)( is| in| on| by| of|:|\s)*(as early as )?(early |mid[- ]?|late )?(immediately|jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|winter|spring)\b[ ,]*(2027)|start(ing)? immediately|immediate start"
LATE_START = r"(start|begin|join)\w*[^.\n]{0,40}\b(summer|fall|june|july|aug(ust)?|sept?(ember)?|mid)\b[^.\n]{0,12}2027|2027 (start|cohort|new grad)|(may|june|spring|summer|december) 2027|class of 2027"

TRACKS = [("Data Analyst", r"\b(data|product|business data|business intelligence|bi)\s+(analyst|analytics)|\bbi (engineer|developer)|business intelligence"),
 ("Data Engineer", r"\bdata (platform |infrastructure )?engineer|analytics engineer"),
 ("Data Scientist", r"\b(data|applied|decision) scien"),
 ("ML Engineer", r"\b(ml|machine learning|mlops|nlp|deep learning)\b"),
 ("AI Engineer", r"\b(ai|llm|genai|generative|agent\w*)\b")]
def track(title):
    for t, rx in TRACKS:
        if re.search(rx, title, re.I): return t
    return "Software Engineer"

def norm_company(c):
    c = re.sub(r"[^a-z0-9 ]", " ", re.sub(r"\(.*?\)", " ", html.unescape(c or "")).lower().replace(".com", "").replace("&", " and ").replace("'", ""))
    c = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company|technologies|technology|labs?|usa|us|services|group|holdings|the|na|plc|lp|llp|careers|and)\b", " ", c)
    return "".join(c.split())

def norm_title(t):
    t = re.sub(r"\(.*?\)|\[.*?\]|\b(job id|req|r|jr)?[\s#_-]*\d{4,}\b", " ", html.unescape(t).lower()) if not re.search(r"\b2027\b", t) else re.sub(r"\(([^)]*)\)", r" \1 ", html.unescape(t).lower())
    t = t.replace("c++", "cpp").replace("full stack", "fullstack").replace("full-stack", "fullstack").replace("back end", "backend").replace("back-end", "backend")
    return " ".join(sorted(set(re.findall(r"[a-z0-9]+", t)) - {"the", "a", "of", "and", "in", "for", "remote", "us", "usa", "hybrid", "onsite"}))

def citizen_line(d):
    """A short requirement such as "US Citizenship" or "Must have U.S. citizenship" with no word like "required"."""
    for line in d.split("\n"):
        l = line.strip(" -*\u2022\u00b7.:;")
        l2, l = l, re.sub(r"(?i)\s*(,|/|\bor\b)+\s*(a )?(lawful )?(permanent residents?|green card holders?)( \(green card\))?", " ", l)   # "citizen or permanent resident" is just as closed
        if len(l) < 90 and re.search(r"\b(u\.?s\.?|united states|american) citizen(s|ship)?\b", l, re.I) and not re.search(r"\b(or|not|no|regardless|status|without|discriminat\w*|prefer\w*|plus|visa|green card|permanent)\b|n't", l, re.I): return l2

def assess(job, cfg):
    """job: title, company, locations, desc (text or ''), salary_text, sponsor_hint. Returns a dict for the page."""
    title, d = job["title"], (job.get("desc") or "").replace("\u2022 ", "")
    out = dict(track=track(title), bucket="match", reason=None, flags=[], score=None, parts={}, have=[], gaps=[], sponsor="Not stated", quote=None, salary=None, reposted=False, big=is_big(norm_company(job["company"])))
    def drop(why, quote=None):
        out.update(bucket="filtered", reason=why, quote=quote); return out
    why = title_ok(title)
    if why: return drop(why)
    if re.search(r"ts/sci|polygraph|\bpoly\b|\bctj\b|clearance|secret\b|clearable", title, re.I) and not re.search(r"no clearance", title, re.I): return drop("Security clearance", title)
    nc = norm_company(job["company"])
    if nc in {norm_company(x) for x in cfg.get("avoid_companies", [])}: return drop("Company on your avoid list")
    where = us_check(job["locations"])
    if where == "foreign" or re.search(r"\((\s*[mfwdxh]\s*[/|]){1,3}\s*[mfwdxh]\s*\)", title, re.I): return drop("Outside the US")
    if where == "unclear" and d and not (US_WORD.search(d) or re.search(rf"\b({STATES})\b|\$\s?\d|401\s?\(?k", d)): return drop("Location looks outside the US")
    if where == "unclear": out["flags"].append("Check location")
    hint = job.get("sponsor_hint") or ""
    rep = hint if hint.startswith("Reposted") else None
    m = re.search(r"Reposted: first listed .*$", d)
    if m: rep = rep or m.group(0)
    if not rep and job.get("first_listed"):
        t = datetime.datetime.fromtimestamp(job["first_listed"]); rep = f"Reposted: first listed {t:%b} {t.day}, {t.year}"
    if not rep and re.search(r"\bre-?post(ed|ing)?\b", title, re.I): rep = "Reposted (says so in the title)"
    if rep:
        out["reposted"] = True
        out["flags"].append(rep)
    if "Citizenship" in hint: return drop("US citizenship required (per Simplify)")
    sal = salary(d, job.get("salary_text"))
    if sal:
        out["salary"] = [int(sal[0]), int(sal[1])]
        if sal[1] < cfg.get("min_salary", 80000): return drop("Salary tops out below $80K")
    known = any(nc == k or (len(k) > 4 and nc.startswith(k)) for k in H1B)
    newgrad = bool(NEWGRAD.search(title) or "2027" in title)
    if not d: out["sponsor"] = "Not checked"
    if not d and any(nc.startswith(k) for k in DEFENSE): out["flags"].append("Defense or government contractor: often needs clearance or citizenship")
    if not d:
        if "Does Not Offer" in hint: out.update(bucket="risk", sponsor="No", quote="Marked 'does not offer sponsorship' by Simplify")
        elif "Offers Sponsorship" in hint: out["sponsor"] = "Yes (per feed)"
        elif known: out["sponsor"] = "Not checked, known H-1B sponsor"
        out["flags"].append("Could not read the posting: check citizenship, sponsorship and start date")
        return drop(rep) if rep and not (is_big(nc) and newgrad and out["bucket"] == "match") else out      # an unread repost is kept only for new-grad roles at large employers

    d = re.sub(r"(?i)[^.\n]*sponsor[^.\n]*export licen[sc]e[^.\n]*", " Mentions export control. ", d)
    q = _find(CITIZEN, d) or citizen_line(d)
    if q: return drop("US citizenship or US-person status required", q)
    q = _find(CLEAR, d)
    if q and not re.search(CLEAR_NEG, q, re.I): return drop("Security clearance", q)
    q = _find(NO_OPT, d)
    if q and re.search(r"opt|cpt|f-?1", q, re.I) and not re.search(r"opt[- ](in|out)", q, re.I): return drop("Excludes OPT/CPT", q)
    if re.search(r"\bITAR\b|export control", d): out["flags"].append("Mentions export control: check US-person rule")
    yrs = min_years(d)
    newgrad = newgrad or bool(re.search(r"new grad|recent graduate|graduating (in|between|by)[^.\n]{0,40}2027|class of 2027|university graduate", d, re.I))
    if yrs is not None and yrs >= 2:
        if not (NEWGRAD.search(title) or "2027" in title): return drop(f"Asks for {yrs}+ years")
        out["flags"].append(f"Mentions {yrs}+ years")
    elif yrs == 1: out["flags"].append("Borderline experience (1 year)")
    q = _find(r"(graduat\w+|degree|class of|completed?)[^.\n]{0,60}\b(2025|2026)\b", d)
    if q and "2027" not in q and "2027" not in title and re.search(r"graduat|class of|degree", q, re.I): return drop("Wants a degree finished before May 2027", q)
    q = _find(EARLY_START, d); late = re.search(LATE_START, title + "\n" + d, re.I)
    if q and not late: return drop("Starts before June 2027", q)
    if re.search(r"ph\.?d\.? (is )?required|must have a ph\.?d", d, re.I): return drop("PhD required")
    if re.search(r"(not|unable|cannot|except|excluding)[^.\n]{0,80}(New Jersey|\bNJ\b)", d): return drop("Not open to New Jersey residents")
    if re.search(r"training fee|placement fee|commission[- ]only|\bunpaid\b", d, re.I): return drop("Fees, commission-only or unpaid")

    ns, ys = _find(NO_SPON, d), re.search(SPON, d, re.I)
    if ns and not (ys and not re.search(NO_SPON, ys.group(0), re.I) and re.search(r"we (do|can|will) sponsor|sponsorship (is )?available", d, re.I) and not re.search(r"\bnot\b|unable|without", ns, re.I)):
        sp = 0; out.update(bucket="risk", sponsor="No", quote=ns)
    elif ys: sp = 15; out["sponsor"] = "Yes"
    elif known: sp = 11; out["sponsor"] = "Not stated, known H-1B sponsor"
    else: sp = 7
    have = [k for k, rx in PROFILE.items() if rx.search(d)]
    gaps = [k for k, rx in GAPS.items() if rx.search(d)]
    cover = len(have) / (len(have) + len(gaps)) if have else 0
    p = {"Skills": round(30 * cover * min(1, (len(have) + 1) / 6)),
         "Experience": 20 if newgrad else 18 if yrs == 0 else 17 if LEVEL1.search(title) else 12,
         "Responsibilities": min(15, 5 * sum(bool(t.search(d)) for t in TOPICS)),
         "Sponsorship": sp, "Start date": 10 if late else 5,
         "Salary and company": (8 if sal else 5) + (2 if known else 0)}
    if not late: out["flags"].append("Start date not stated, verify")
    out.update(score=sum(p.values()), parts=p, have=have, gaps=gaps)
    m = re.search(r"(apply by|application deadline|applications? close[sd]?( on)?|deadline to apply)[^.\n]{0,60}", d, re.I)
    if m: out["flags"].append(m.group(0).strip()[:90])
    if rep and (out["score"] < (65 if is_big(nc) else 80) or out["bucket"] == "risk"): return drop(rep)      # reposts must earn their place
    return out
