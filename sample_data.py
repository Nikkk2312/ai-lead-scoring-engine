"""
Built-in sample data: 40 fictional companies for the one-click demo.

Every company here is made up. The domains end in .example, a name reserved
for documentation that can never be a real website. Nothing in this file
describes a real business.

What is hand-written and what is computed
-----------------------------------------
Hand-written: the company facts (country, industry, size, tools, hiring), a
short stand-in for the website text, and a sample "LLM" note per company
(soft score, key signal, reasoning, outreach line) so the demo can show what
LLM output looks like without Ollama running.

Computed by the real engine at load time: the fit, engagement and intent
scores, the final score, the tier, the buying stage and the matrix cell. So
the numbers on the demo dashboard follow the same rules as a real run.
"""
import json
from datetime import datetime

# Sentences used to build the stand-in website text. Each key adds one sentence.
# The intent and event scanners in signals.py read this text like a real page.
SITE_BLOCKS = {
    "demo": "Request a demo to see the product with your own numbers.",
    "trial": "Start a free trial in two minutes.",
    "pricing": "Simple pricing for teams of every size.",
    "case": "Read the case study from a customer who cut reporting time in half.",
    "roi": "Try the ROI calculator to estimate your savings.",
    "webinar": "Join our next webinar on the first Tuesday of each month.",
    "conference": "Meet the team at our annual user conference.",
    "summit": "Talks from the customer summit are now online.",
    "workshop": "Sign up for a hands-on workshop.",
    "hackathon": "Our spring hackathon is open to all builders.",
}

# Neutral filler, free of industry words, intent phrases and event words, so
# it only changes the length of the text and nothing else in the score.
_FILLER = (
    "Our team works with customers in many regions and answers every message within one working day. "
    "We publish a short update each month with what changed and what comes next. "
    "Stories from the people who use it every day are on the customers page. "
    "The help centre has guides for the first week, the first month and the first year. "
    "Security notes, uptime history and the status page are open to everyone. "
)


def _site_text(description: str, size: str, blocks: list[str]) -> str:
    if size == "none":
        return ""
    text = description + " " + " ".join(SITE_BLOCKS[b] for b in blocks)
    target = 2300 if size == "rich" else 700
    while len(text) < target:
        text += " " + _FILLER
    return text[:3000]


def _row(name, domain, country, industry, classified, founded, employees, tech, jobs,
         competitors, social, site, blocks, soft, key_signal, reasoning, outreach,
         description, flags=None):
    return {
        "company_name": name, "domain": domain, "hq_country": country, "industry": industry,
        "industry_classified": classified, "founding_year": founded, "employee_estimate": employees,
        "tech_stack": tech, "careers_jobs_count": jobs, "competitor_tech": competitors,
        "social": social, "site": site, "blocks": blocks, "soft_score": soft,
        "key_signal": key_signal, "reasoning": reasoning, "outreach_line": outreach,
        "description": description, "signal_flags": flags or {},
    }


SAMPLE_ROWS = [
    # --- Strong fit, busy hiring, clear buying signals ---
    _row("Brightloop Analytics", "brightloop.example", "United States", "software", "B2B SaaS - Revenue Analytics",
         2016, "201-500", ["Google Tag Manager", "HubSpot", "Segment", "Mixpanel", "Intercom", "React/Next.js", "Sentry"],
         140, ["hubspot", "intercom", "gong"], "LT", "rich", ["demo", "pricing", "case", "webinar", "conference"], 36,
         "Hiring across sales and data while running a monthly webinar series",
         "Mid-size analytics vendor in the target market with a modern revenue stack and steady hiring. The public demo and case study pages point to an active sales motion.",
         "Saw the new Brightloop webinar series on pipeline forecasting. Curious how your team scores the sign-ups it brings in.",
         "Revenue analytics platform that helps growth teams at scale see which accounts will close this quarter.",
         {"funding": "Brightloop Analytics raises Series B to expand in Europe (sample)"}),
    _row("Quillstack", "quillstack.example", "United Kingdom", "saas", "B2B SaaS - Document Automation",
         2018, "51-200", ["Google Tag Manager", "HubSpot", "Hotjar", "Amplitude", "Intercom", "Cloudflare"],
         45, ["hubspot", "intercom"], "LT", "rich", ["demo", "trial", "pricing", "webinar"], 33,
         "Free trial plus demo flow shows a product-led and sales-assisted mix",
         "Young document automation vendor with strong product analytics in place. Good fit on size, geography and tooling.",
         "Your free trial flow at Quillstack is one of the cleanest I have seen. How do you decide which trial accounts get a call?",
         "Document automation platform for legal and finance teams that need contracts out the door faster."),
    _row("Harborline Pay", "harborlinepay.example", "United States", "fintech", "Fintech - Payments Infrastructure",
         2014, "501-1000", ["Google Tag Manager", "Salesforce", "Marketo", "Segment", "6sense", "Datadog", "Sentry"],
         180, ["salesforce", "marketo", "6sense"], "LT", "rich", ["demo", "case", "roi", "conference", "summit"], 37,
         "Enterprise sales stack already in place and 180 open roles",
         "Payments infrastructure company at growth stage with an enterprise go-to-market stack. Heavy hiring and an ROI calculator suggest active deal cycles.",
         "Harborline Pay is hiring across revenue operations. Happy to share how other payments teams rank inbound accounts.",
         "Payments infrastructure platform that lets enterprise finance teams move money across 40 countries.",
         {"funding": "Harborline Pay closes growth round at higher valuation (sample)", "headcount_trend": "growing"}),
    _row("Tidewater Cloud", "tidewatercloud.example", "Germany", "cloud", "Cloud Infrastructure",
         2015, "201-500", ["Google Tag Manager", "HubSpot", "Clearbit", "Datadog", "LaunchDarkly", "Sentry"],
         60, ["hubspot", "clearbit"], "LT", "rich", ["demo", "pricing", "case", "summit"], 32,
         "Clear pricing page and a customer summit point to a mature funnel",
         "German cloud hosting vendor that matches the target profile on every firmographic rule. Engagement is solid but not exceptional.",
         "Noticed Tidewater Cloud published talks from its customer summit. Which accounts from that list are you chasing first?",
         "Cloud infrastructure platform for teams that want European hosting with enterprise support."),
    _row("Lumenridge AI", "lumenridge.example", "Canada", "artificial intelligence", "AI - Demand Forecasting",
         2019, "51-200", ["Google Tag Manager", "Segment", "Mixpanel", "Intercom", "React/Next.js", "Sentry"],
         35, ["intercom"], "LT", "rich", ["demo", "trial", "case", "webinar", "hackathon"], 34,
         "Fast-growing AI team with demo, trial and case study pages all live",
         "Early growth AI company with good tooling and visible buying language on the site. Smaller team, so deal size may be modest.",
         "The Lumenridge forecasting demo is impressive. How do you qualify the teams that sign up for a trial?",
         "AI platform that forecasts demand for retail and supply teams so they can plan growth with less waste.",
         {"funding": "Lumenridge AI raises seed round for forecasting models (sample)"}),
    _row("Pebblecart", "pebblecart.example", "Australia", "e-commerce", "E-commerce Platform",
         2017, "201-500", ["Google Tag Manager", "HubSpot", "Hotjar", "Segment", "Shopify", "Zendesk"],
         75, ["hubspot", "zoominfo"], "LT", "rich", ["demo", "pricing", "case", "conference"], 31,
         "Hiring 75 roles and using two sales tools already",
         "Australian commerce platform in the target market with a healthy engagement profile. Intent signals are present but not urgent.",
         "Pebblecart keeps adding merchant tools. Curious how you pick which merchants your sales team calls first.",
         "E-commerce platform that helps independent brands scale online stores across Australia and New Zealand."),
    _row("Fernway Systems", "fernway.example", "United States", "software", "B2B SaaS - Field Service",
         2012, "501-1000", ["Google Tag Manager", "Salesforce", "Marketo", "Gong", "Zendesk", "Pendo"],
         110, ["salesforce", "marketo", "gong"], "LT", "rich", ["demo", "case", "roi", "webinar"], 35,
         "Enterprise sales tooling and more than 100 open positions",
         "Established field service vendor with an enterprise motion. Strong on every dimension, with clear expansion language.",
         "Fernway is hiring in sales operations. Would a faster way to rank inbound field service leads help the new team?",
         "Field service platform for enterprise teams that manage technicians, parts and customer visits at scale."),
    _row("Siltstone Data", "siltstonedata.example", "United Kingdom", "data", "Data Infrastructure",
         2016, "201-500", ["Google Tag Manager", "HubSpot", "Amplitude", "Datadog", "Sentry", "Cloudflare"],
         50, ["hubspot"], "LT", "rich", ["demo", "trial", "webinar"], 30,
         "Product analytics in place and a public trial",
         "UK data tooling vendor with a good firmographic match. Engagement is moderate and the buying signals are mostly self-serve.",
         "Siltstone's trial onboarding is thoughtful. How does your team spot the trial accounts that are ready to talk?",
         "Data infrastructure platform that moves events from apps to warehouses without custom pipelines."),
    _row("Oakframe Automation", "oakframe.example", "Germany", "automation", "Workflow Automation",
         2015, "201-500", ["Google Tag Manager", "HubSpot", "Drift", "Mixpanel", "Intercom", "Heap"],
         65, ["hubspot", "drift", "intercom"], "LT", "rich", ["demo", "pricing", "roi", "workshop", "webinar"], 33,
         "Chat, analytics and CRM tools all present with an ROI calculator",
         "Workflow automation company with a full marketing stack and plenty of buying language on the site.",
         "Oakframe's ROI calculator is a strong piece. Which of the people who use it turn into real pipeline?",
         "Workflow automation platform that connects finance and operations tools for mid-size manufacturers."),
    _row("Kestrelworks", "kestrelworks.example", "United States", "saas", "B2B SaaS - Customer Success",
         2017, "201-500", ["Google Tag Manager", "Salesforce", "Gong", "Segment", "Pendo", "Zendesk", "Sentry"],
         90, ["salesforce", "gong", "outreach"], "LT", "rich", ["demo", "case", "pricing", "conference", "summit"], 35,
         "Customer success vendor with an outbound stack and a yearly conference",
         "Strong match on fit and engagement. The team already buys sales tools and runs events, so timing looks good.",
         "Kestrelworks runs a busy event calendar. How do you rank the accounts that attend against your target list?",
         "Customer success platform that helps subscription businesses keep and grow enterprise accounts.",
         {"headcount_trend": "growing"}),
    _row("Larkspur Ledger", "larkspurledger.example", "Canada", "fintech", "Fintech - Accounting Automation",
         2018, "51-200", ["Google Tag Manager", "HubSpot", "Hotjar", "Intercom", "Cloudflare"],
         28, ["hubspot", "intercom"], "LT", "rich", ["demo", "trial", "pricing"], 31,
         "Accounting automation startup with trial, demo and pricing pages",
         "Good fit on market and size. Hiring is light, so engagement trails the stronger leads.",
         "Larkspur Ledger makes month-end close look easy. How do you decide which trial users hear from sales?",
         "Accounting automation platform for small finance teams that want month-end close done in days."),
    _row("Mapleforge Software", "mapleforge.example", "Canada", "software", "B2B SaaS - Procurement",
         2013, "501-1000", ["Google Tag Manager", "Salesforce", "Marketo", "Clearbit", "Heap", "Zendesk"],
         120, ["salesforce", "marketo", "clearbit"], "LT", "rich", ["demo", "case", "roi", "summit"], 34,
         "Enterprise procurement vendor hiring 120 roles",
         "Mature procurement software company with a complete enterprise stack. Fit and engagement are both high.",
         "Mapleforge is growing its sales team quickly. Could sharper account ranking help the new reps ramp?",
         "Procurement platform that helps enterprise buyers manage suppliers, contracts and spend."),

    # --- Decent fit with gaps: worth nurturing ---
    _row("Mossgate Software", "mossgate.example", "United States", "software", "B2B SaaS - Project Planning",
         2009, "1001-5000", ["Google Analytics", "HubSpot", "WordPress"],
         40, ["hubspot"], "L", "rich", ["pricing", "case"], 24,
         "Large team but a light marketing stack",
         "Fits the market and geography. Few modern sales tools were found, which lowers the tech and engagement scores.",
         "Mossgate has been building planning tools for years. Is lead ranking still done by hand there?",
         "Project planning software used by agencies and in-house teams."),
    _row("Bluefern Health", "bluefernhealth.example", "United States", "healthtech", "Healthtech - Patient Scheduling",
         2016, "201-500", ["Google Tag Manager", "HubSpot", "Zendesk"],
         25, ["hubspot"], "LT", "rich", ["demo", "case", "webinar"], 26,
         "Healthcare vendor with demo requests and a webinar programme",
         "Industry is outside the main target list, though the site describes a software product. Engagement is good.",
         "Bluefern's scheduling webinars draw a crowd. How do you separate clinics that are ready to buy from the curious?",
         "Patient scheduling software that helps clinics cut no-shows and fill open slots."),
    _row("Cinderpeak Labs", "cinderpeak.example", "Netherlands", "saas", "B2B SaaS - Developer Tools",
         2019, "11-50", ["Google Tag Manager", "Segment", "Mixpanel", "Sentry", "LaunchDarkly"],
         8, [], "LT", "rich", ["trial", "pricing", "hackathon"], 27,
         "Small developer tools team with a self-serve trial",
         "Right industry but outside the target countries and below the ideal size. Product analytics are in place.",
         "Cinderpeak ships fast for a small team. When a trial account grows, how does sales find out?",
         "Developer tools startup that makes feature rollouts safer for small engineering teams."),
    _row("Wavelength Learning", "wavelengthlearning.example", "India", "edtech", "Edtech - Corporate Training",
         2015, "501-1000", ["Google Tag Manager", "HubSpot", "Hotjar", "Zendesk", "WordPress"],
         85, ["hubspot"], "LT", "rich", ["demo", "case", "webinar", "workshop"], 25,
         "Corporate training provider with active events and steady hiring",
         "Outside the target geography and industry list for this profile. Events and hiring keep engagement and intent up.",
         "Wavelength runs a full workshop calendar. Which attendees does your team follow up with first?",
         "Corporate training platform that helps enterprise teams build skills through live workshops."),
    _row("Sablemoor Logistics", "sablemoor.example", "United Kingdom", "logistics", "Logistics - Freight Software",
         2011, "201-500", ["Google Tag Manager", "Salesforce", "Zendesk"],
         38, ["salesforce"], "L", "rich", ["demo", "roi"], 22,
         "Freight operator using a CRM and offering an ROI calculator",
         "Logistics is not a target industry here, but the site describes a digital product. Geography and size fit.",
         "Sablemoor's ROI calculator stood out. Do the people who fill it in get ranked before a rep calls?",
         "Freight management company with a digital booking product for UK shippers."),
    _row("Ironbark Security", "ironbarksecurity.example", "Australia", "cybersecurity", "Cybersecurity - Identity",
         2014, "201-500", ["Google Tag Manager", "Marketo", "Datadog", "Sentry"],
         28, ["marketo"], "LT", "rich", ["demo", "case", "conference"], 24,
         "Security vendor with marketing automation in place and a conference presence",
         "Reasonable engagement and some buying language. The industry sits outside the default profile, which holds the fit score back.",
         "Ironbark is at a lot of security events this year. How do you rank the badge scans afterwards?",
         "Identity security software that protects enterprise workforces from account takeover."),
    _row("Thistledown Apps", "thistledown.example", "United Kingdom", "saas", "B2B SaaS - Booking Tools",
         2021, "11-50", ["Google Analytics", "Intercom", "Cloudflare"],
         4, ["intercom"], "T", "thin", ["trial", "pricing"], 21,
         "Very young company with a trial and public pricing",
         "Right market and country, but small and early. Little hiring and a thin website.",
         "Thistledown is off to a quick start. When sign-ups pick up, how will you decide who to call?",
         "Booking tools for small studios and clinics."),
    _row("Glasswing Media", "glasswingmedia.example", "United States", "digital", "Digital Media - Newsletters",
         2013, "51-200", ["Google Tag Manager", "HubSpot", "WordPress", "Cloudflare"],
         12, ["hubspot"], "LT", "rich", ["pricing", "webinar"], 14,
         "Digital publisher selling sponsorship packages",
         "Matches on geography, industry wording and size. Buying signals are weak and hiring is light.",
         "Glasswing's newsletters reach a lot of operators. Do you rank the advertisers who ask about sponsorships?",
         "Digital media company that publishes trade newsletters for operations leaders."),
    _row("Redwillow Travel", "redwillow.example", "Spain", "internet", "Online Travel Booking",
         2010, "201-500", ["Google Tag Manager", "Hotjar", "Cloudflare", "Zendesk"],
         33, [], "LT", "rich", ["case", "conference"], 19,
         "Consumer travel site with some hiring",
         "Outside the target geography and mostly consumer facing. Fit is partial and intent is low.",
         "Redwillow covers a lot of destinations. Is there a partner sales team that ranks agency leads?",
         "Online travel booking company for city breaks across southern Europe."),
    _row("Elmhurst People", "elmhurstpeople.example", "Germany", "saas", "B2B SaaS - HR Software",
         2016, "201-500", ["Google Tag Manager", "HubSpot", "Hotjar", "Intercom"],
         48, ["hubspot", "intercom"], "L", "thin", ["demo", "pricing"], 24,
         "HR software vendor with demo requests and public pricing",
         "Good firmographic match. The site is thin, so less was learned about intent.",
         "Elmhurst People keeps HR simple. How do demo requests get sorted before a rep sees them?",
         "HR software for mid-size companies in Germany and Austria."),
    _row("Cobaltline Mobility", "cobaltline.example", "Singapore", "technology", "Mobility Technology",
         2017, "501-1000", ["Google Tag Manager", "Salesforce", "Amplitude", "Datadog"],
         95, ["salesforce"], "LT", "rich", ["demo", "case", "summit"], 23,
         "Regional mobility company hiring close to 100 roles",
         "Outside the target countries. Technology fit and hiring are good, intent is moderate.",
         "Cobaltline is hiring fast in Singapore. Does the fleet sales team rank operators before outreach?",
         "Mobility technology company that runs fleet software for delivery operators in Southeast Asia."),
    _row("Hollowpine Games", "hollowpine.example", "Sweden", "software", "Game Development Tools",
         2018, "51-200", ["Google Analytics", "Sentry", "Cloudflare"],
         15, [], "T", "rich", ["trial", "hackathon"], 18,
         "Developer tools studio with a free trial and a hackathon",
         "Software company outside the target countries with no sales tooling found. Low engagement.",
         "Hollowpine's hackathon looked fun. Do studios that try the tools ever get a follow-up from sales?",
         "Tools for small game studios that want faster builds."),
    _row("Quartzlane Insurance", "quartzlane.example", "United States", "insurance", "Insurtech - Small Business Cover",
         2015, "201-500", ["Google Tag Manager", "Salesforce", "Zendesk"],
         42, ["salesforce"], "LT", "rich", ["demo", "roi", "case"], 22,
         "Insurer with a CRM in place and an ROI calculator",
         "Insurance is not on the target list, though the site talks about a digital product. Geography and size fit.",
         "Quartzlane makes small business cover easy to quote. How do broker enquiries get ranked today?",
         "Insurance provider with a digital quoting product for small businesses."),
    _row("Amberfield Energy", "amberfield.example", "Canada", "cleantech", "Cleantech - Energy Monitoring",
         2014, "51-200", ["Google Tag Manager", "HubSpot", "WordPress"],
         22, ["hubspot"], "L", "rich", ["demo", "case", "webinar"], 15,
         "Energy monitoring vendor with demo and case study pages",
         "Industry is outside the main list. Country and size fit, and there is some buying language on the site.",
         "Amberfield's monitoring case study was clear. Which building owners does your team call back first?",
         "Energy monitoring hardware and software for commercial buildings."),
    _row("Verdanza Markets", "verdanza.example", "Brazil", "e-commerce", "E-commerce Marketplace",
         2016, "1001-5000", ["Google Tag Manager", "Segment", "Hotjar", "Zendesk", "Cloudflare"],
         130, [], "LT", "rich", ["case", "conference"], 22,
         "Large marketplace hiring 130 roles",
         "Target industry and heavy hiring, but outside the target countries and above the ideal size.",
         "Verdanza is hiring across Brazil. Does the seller team rank merchants before onboarding calls?",
         "E-commerce marketplace connecting regional sellers with shoppers across Brazil."),
    _row("Juneberry Finance", "juneberryfinance.example", "United States", "fintech", "Fintech - Expense Cards",
         2020, "51-200", ["Google Tag Manager", "Segment", "Amplitude", "Intercom", "Sentry"],
         30, ["intercom"], "LT", "thin", ["demo", "pricing"], 28,
         "Young fintech with product analytics and a demo flow",
         "Good match on market and country. The company is young and the site is thin, so confidence is lower.",
         "Juneberry's card product is moving quickly. How do you rank the finance teams that book a demo?",
         "Expense cards and spend controls for growing finance teams."),

    # --- Poor fit or too little data ---
    _row("Greywick Mills", "greywickmills.example", "United States", "manufacturing", "Textile Manufacturing",
         1958, "10001+", ["WordPress"],
         6, [], "L", "thin", [], 8,
         "Legacy manufacturer far above the size range",
         "Old, very large manufacturer with no sales tooling found. Not the kind of company this profile targets.",
         "", "Family-owned textile mill group."),
    _row("Oldferry Hardware", "oldferryhardware.example", "United Kingdom", "retail", "Hardware Retail",
         1974, "11-50", ["WordPress"],
         0, [], "", "thin", [], 6,
         "Small local retailer",
         "Local hardware shop with a basic website. No match on industry, size or tooling.",
         "", "Hardware shop serving trades and households."),
    _row("Norgate Freight", "norgatefreight.example", "Poland", "logistics", "Road Freight",
         1990, "501-1000", ["Google Analytics"],
         14, [], "L", "thin", [], 9,
         "Regional haulier with little online presence",
         "Outside the target geography and industry. Some hiring, but nothing that suggests a buying need.",
         "", ""),
    _row("Bramblewick Bakery", "bramblewick.example", "United States", "food", "Food Production",
         2011, "1-10", ["Shopify"],
         0, [], "T", "thin", [], 5,
         "Very small consumer business",
         "A handful of staff selling baked goods online. Too small and not a business buyer.",
         "", "Small-batch bakery with an online shop."),
    _row("Halcyon Dice Group", "halcyondice.example", "Malta", "gambling", "Online Gambling",
         2012, "201-500", ["Google Tag Manager", "Hotjar", "Cloudflare"],
         25, [], "LT", "rich", ["pricing"], 10,
         "Blocked industry",
         "Gambling is on the blocked industry list for this profile, so the lead is disqualified whatever the other signals say.",
         "", "Operator of online casino games."),
    _row("Ashfen Legal", "ashfenlegal.example", "United Kingdom", "legal", "Law Firm",
         1985, None, ["WordPress", "Google Analytics"],
         3, [], "L", "thin", [], 9,
         "Law firm with a brochure website",
         "Right country, wrong industry. No tooling or buying language was found.",
         "", "Commercial law firm."),
    _row("Sunmoor Farms", "sunmoorfarms.example", "New Zealand", "agriculture", "Dairy Farming",
         1996, "51-200", [],
         0, [], "", "thin", [], 4,
         "Agricultural producer",
         "Farm group with a simple site. Nothing here matches the target profile.",
         "", "Dairy farm cooperative."),
    _row("Kiteline Print", "kitelineprint.example", "India", "printing", "Commercial Printing",
         2005, None, [],
         0, [], "", "none", [], 3,
         "No working website found",
         "No website could be read and nothing else is known. The low confidence reflects that.",
         "", ""),
    _row("Tallowmere Textiles", "tallowmere.example", "Bangladesh", "textiles", "Garment Manufacturing",
         2001, "5001-10000", ["WordPress"],
         18, [], "L", "thin", [], 7,
         "Large garment maker outside target markets",
         "Wrong industry and geography, and above the size range.",
         "", ""),
    _row("Pinewharf Builders", "pinewharf.example", "Canada", "construction", "Commercial Construction",
         1998, "201-500", ["Google Analytics", "WordPress"],
         9, [], "L", "thin", [], 11,
         "Construction firm in a target country",
         "Country and size fit, but construction is outside the target list and there are no buying signals.",
         "", "Commercial building contractor."),
    _row("Coralbight Resorts", "coralbight.example", "Thailand", "hospitality", "Hotels and Resorts",
         2008, "501-1000", ["Google Tag Manager", "Cloudflare"],
         27, [], "LT", "rich", [], 8,
         "Consumer hospitality brand",
         "Resort operator selling to holidaymakers. Not a business software buyer.",
         "", "Beach resort operator with four properties."),
    _row("Marlowfinch Architects", "marlowfinch.example", "Ireland", "architecture", "Architecture Practice",
         None, "11-50", ["WordPress"],
         2, [], "L", "thin", [], 9,
         "Small professional practice",
         "Small architecture practice outside the target industries with no tooling found.",
         "", "Architecture practice for homes and small offices."),
]


def build_sample_lead(row: dict) -> dict:
    """Turn one sample row into the same shape the enrichment step produces."""
    from signals import scan_events, scan_intent_keywords
    from enrichment import compute_site_hash, guess_email_pattern

    site_text = _site_text(row["description"], row["site"], row["blocks"])
    jobs = row["careers_jobs_count"]
    signal = "high_hiring" if jobs >= 5 else "moderate_hiring" if jobs >= 2 else "some_hiring" if jobs >= 1 else "none"
    slug = row["domain"].split(".")[0]
    return {
        "company_name": row["company_name"],
        "domain": row["domain"],
        "website_status": 200 if row["site"] != "none" else None,
        "site_text": site_text,
        "site_text_hash": compute_site_hash(site_text),
        "tech_stack": list(row["tech_stack"]),
        "founding_year": row["founding_year"],
        "hq_country": row["hq_country"],
        "industry": row["industry"],
        "industry_classified": row["industry_classified"],
        "employee_estimate": row["employee_estimate"],
        "description": row["description"] or None,
        "social_linkedin": f"https://linkedin.example/company/{slug}" if "L" in row["social"] else None,
        "social_twitter": f"https://social.example/{slug}" if "T" in row["social"] else None,
        "favicon_url": None,
        "email_pattern": guess_email_pattern(row["domain"]),
        "careers_jobs_count": jobs,
        "careers_signal": json.dumps({"jobs_count": jobs, "signal": signal, "roles": []}),
        "competitor_tech": list(row["competitor_tech"]),
        "event_mentions": scan_events(site_text),
        "intent_signals": scan_intent_keywords(site_text),
        "signal_flags": dict(row["signal_flags"]),
        "enriched_at": datetime.now().isoformat(),
    }


def sample_snapshot(domain: str) -> dict | None:
    """
    The saved snapshot of one built-in sample company, or None for any other domain.

    The pipeline uses this in place of a website fetch, so the sample file can
    be scored end to end with no network. The buying words, events and timing
    signals are left out here: the pipeline works those out itself from the
    snapshot text, the same way it does for a real website.
    """
    row = next((r for r in SAMPLE_ROWS if r["domain"] == domain), None)
    if row is None:
        return None
    lead = build_sample_lead(row)
    lead.pop("event_mentions", None)
    lead.pop("intent_signals", None)
    lead["sample_signal_flags"] = lead.pop("signal_flags", {})
    return lead


def score_sample(row: dict, icp_name: str = "default") -> dict:
    """Score one sample row with the real engine and attach the hand-written sample notes."""
    from scoring import score_lead
    from llm_engine import rule_based_next_action, rule_based_objections, rule_based_persona

    lead = build_sample_lead(row)
    sample_llm = {
        "soft_score": row["soft_score"],
        "reasoning": row["reasoning"],
        "key_signal": row["key_signal"],
        "llm_used": True,
    }
    result = score_lead(lead, icp_name, llm_result=sample_llm, verbose=False)
    result["outreach_line"] = row["outreach_line"] if result["tier"] in ("Hot", "Warm") else ""
    result["synthesis"] = ""
    result["next_action"] = json.dumps(rule_based_next_action(result))
    result["objections"] = json.dumps(rule_based_objections(result))
    result["target_persona"] = json.dumps(rule_based_persona(result)) if result["tier"] in ("Hot", "Warm") else ""
    result["sources"] = {"sample": "built_in_sample_data"}
    return result


def seed_sample_data(icp_name: str = "default") -> int:
    """
    Load the 40 sample companies into the database as one run.
    Safe to call more than once: companies are matched by domain, so the list
    never grows past 40. Returns the number of companies loaded.
    """
    from database import (
        init_db, create_run, complete_run, upsert_company, save_score, record_score_history,
    )
    init_db()
    run_id = create_run(icp_name, len(SAMPLE_ROWS), "sample-data")
    counts = {"Hot": 0, "Warm": 0, "Cold": 0}
    for row in SAMPLE_ROWS:
        result = score_sample(row, icp_name)
        company_id = upsert_company(result)
        save_score(company_id, run_id, result)
        record_score_history(result["domain"], result["total_score"], result["tier"], icp_name, result)
        counts[result["tier"]] += 1
    complete_run(run_id, counts["Hot"], counts["Warm"], counts["Cold"], 0)
    return len(SAMPLE_ROWS)


def sample_csv_text() -> str:
    """The sample lead list as CSV text (this is what sample_leads.csv holds)."""
    import csv
    import io
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["company_name", "domain", "hq_country", "industry", "founding_year",
                     "employee_estimate", "description"])
    for r in SAMPLE_ROWS:
        writer.writerow([r["company_name"], r["domain"], r["hq_country"], r["industry"],
                         r["founding_year"], r["employee_estimate"], r["description"]])
    return buf.getvalue()
