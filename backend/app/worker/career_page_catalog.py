"""
Global career page catalog — 250+ predefined major Indian & Global tech companies
organized into selectable Career Page Packages.

Every user receives the predefined packages by default (filtered by their
JobSearchConfig keywords, location, experience level, and blacklist).
Users can also customize which packages are active or add custom career URLs.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CareerPageEntry:
    url: str
    company: str
    ats: str = "generic"
    package: str = "global-ai-devtools"
    tags: list[str] = field(default_factory=list)
    regions: list[str] | None = None
    notes: str = ""


CAREER_PACKAGES: list[dict[str, str]] = [
    {
        "id": "india-unicorns",
        "label": "India Unicorns & Consumer Tech",
        "description": "Eternal (Zomato), Swiggy, Zepto, Flipkart, Meesho, Nykaa, Ola, Dream11, Lenskart & more.",
        "region": "in",
    },
    {
        "id": "india-fintech",
        "label": "India FinTech & Payments",
        "description": "Groww, Razorpay, PhonePe, CRED, Zerodha, Paytm, Cashfree, Juspay, Pine Labs & more.",
        "region": "in",
    },
    {
        "id": "india-saas-tech",
        "label": "India SaaS & Product Startups",
        "description": "Postman, BrowserStack, Freshworks, Zoho, Chargebee, Hasura, Druva, Darwinbox & more.",
        "region": "in",
    },
    {
        "id": "india-engineering-centers",
        "label": "India Engineering Centers & Consultancies",
        "description": "Konrad, Atlassian, Uber, Microsoft, Google, Amazon, Adobe, Intuit, Walmart Global Tech & more.",
        "region": "in",
    },
    {
        "id": "global-ai-devtools",
        "label": "Global AI, Cloud & Remote Tech",
        "description": "Stripe, Figma, Vercel, Supabase, Linear, OpenAI, Anthropic, Databricks, Cloudflare & more.",
        "region": "global",
    },
]

# Compact catalog tuples: (company, url, ats, package, regions)
_RAW_ENTRIES: list[tuple[str, str, str, str, list[str]]] = [
    # ── India Unicorns & Consumer Tech (50) ──────────────────────────────────
    ("Eternal (Zomato)", "https://www.zomato.com/careers", "generic", "india-unicorns", ["in"]),
    ("Swiggy", "https://careers.swiggy.com", "generic", "india-unicorns", ["in"]),
    ("Zepto", "https://www.zeptonow.com/careers", "generic", "india-unicorns", ["in"]),
    ("Flipkart", "https://www.flipkartcareers.com", "generic", "india-unicorns", ["in"]),
    ("Meesho", "https://jobs.lever.co/meesho", "lever", "india-unicorns", ["in"]),
    ("Nykaa", "https://www.nykaa.com/careers", "generic", "india-unicorns", ["in"]),
    ("Ola", "https://www.olacabs.com/careers", "generic", "india-unicorns", ["in"]),
    ("Ola Electric", "https://www.olaelectric.com/careers", "generic", "india-unicorns", ["in"]),
    ("Dream11", "https://jobs.lever.co/dreamsports", "lever", "india-unicorns", ["in"]),
    ("Lenskart", "https://www.lenskart.com/careers", "generic", "india-unicorns", ["in"]),
    ("Cars24", "https://www.cars24.com/careers", "generic", "india-unicorns", ["in"]),
    ("Spinny", "https://www.spinny.com/careers", "generic", "india-unicorns", ["in"]),
    ("Urban Company", "https://www.urbancompany.com/careers", "generic", "india-unicorns", ["in"]),
    ("ShareChat", "https://sharechat.com/careers", "generic", "india-unicorns", ["in"]),
    ("Dailyhunt", "https://www.dailyhunt.in/careers", "generic", "india-unicorns", ["in"]),
    ("InMobi", "https://www.inmobi.com/company/careers", "generic", "india-unicorns", ["in"]),
    ("Glance", "https://glance.com/careers", "generic", "india-unicorns", ["in"]),
    ("OYO", "https://www.oyorooms.com/careers", "generic", "india-unicorns", ["in"]),
    ("MakeMyTrip", "https://careers.makemytrip.com", "generic", "india-unicorns", ["in"]),
    ("Ixigo", "https://www.ixigo.com/careers", "generic", "india-unicorns", ["in"]),
    ("Delhivery", "https://www.delhivery.com/careers", "generic", "india-unicorns", ["in"]),
    ("Shiprocket", "https://www.shiprocket.in/careers", "generic", "india-unicorns", ["in"]),
    ("Porter", "https://porter.in/careers", "generic", "india-unicorns", ["in"]),
    ("BigBasket", "https://www.bigbasket.com/careers", "generic", "india-unicorns", ["in"]),
    ("Blinkit", "https://blinkit.com/careers", "generic", "india-unicorns", ["in"]),
    ("Dunzo", "https://www.dunzo.com/careers", "generic", "india-unicorns", ["in"]),
    ("Pharmeasy", "https://pharmeasy.in/careers", "generic", "india-unicorns", ["in"]),
    ("Tata 1mg", "https://www.1mg.com/careers", "generic", "india-unicorns", ["in"]),
    ("Practo", "https://www.practo.com/company/careers", "generic", "india-unicorns", ["in"]),
    ("Cult.fit", "https://www.cult.fit/careers", "generic", "india-unicorns", ["in"]),
    ("BookMyShow", "https://in.bookmyshow.com/careers", "generic", "india-unicorns", ["in"]),
    ("Myntra", "https://careers.myntra.com", "generic", "india-unicorns", ["in"]),
    ("Ajio", "https://www.ajio.com/careers", "generic", "india-unicorns", ["in"]),
    ("Udaan", "https://udaan.com/careers", "generic", "india-unicorns", ["in"]),
    ("Moglix", "https://www.moglix.com/careers", "generic", "india-unicorns", ["in"]),
    ("Infra.Market", "https://infra.market/careers", "generic", "india-unicorns", ["in"]),
    ("OfBusiness", "https://www.ofbusiness.com/careers", "generic", "india-unicorns", ["in"]),
    ("NoBroker", "https://www.nobroker.in/careers", "generic", "india-unicorns", ["in"]),
    ("Livspace", "https://www.livspace.com/in/careers", "generic", "india-unicorns", ["in"]),
    ("PhysicsWallah", "https://www.pw.live/careers", "generic", "india-unicorns", ["in"]),
    ("Unacademy", "https://unacademy.com/careers", "generic", "india-unicorns", ["in"]),
    ("upGrad", "https://www.upgrad.com/careers", "generic", "india-unicorns", ["in"]),
    ("Scaler", "https://www.scaler.com/careers", "generic", "india-unicorns", ["in"]),
    ("Vedantu", "https://www.vedantu.com/careers", "generic", "india-unicorns", ["in"]),
    ("Eruditus", "https://eruditus.com/careers", "generic", "india-unicorns", ["in"]),
    ("Ather Energy", "https://www.atherenergy.com/careers", "generic", "india-unicorns", ["in"]),
    ("Rapido", "https://www.rapido.bike/Careers", "generic", "india-unicorns", ["in"]),
    ("BluSmart", "https://blu-smart.com/careers", "generic", "india-unicorns", ["in"]),
    ("CarDekho", "https://www.cardekho.com/careers", "generic", "india-unicorns", ["in"]),
    ("Info Edge (Naukri)", "https://www.infoedge.in/careers", "generic", "india-unicorns", ["in"]),

    # ── India FinTech & Payments (45) ────────────────────────────────────────
    ("Groww", "https://groww.in/careers", "generic", "india-fintech", ["in"]),
    ("Razorpay", "https://boards.greenhouse.io/razorpay", "greenhouse", "india-fintech", ["in"]),
    ("CRED", "https://boards.greenhouse.io/cred", "greenhouse", "india-fintech", ["in"]),
    ("PhonePe", "https://www.phonepe.com/careers", "generic", "india-fintech", ["in"]),
    ("Zerodha", "https://zerodha.com/careers", "generic", "india-fintech", ["in"]),
    ("Paytm", "https://paytm.com/careers", "generic", "india-fintech", ["in"]),
    ("Upstox", "https://upstox.com/careers", "generic", "india-fintech", ["in"]),
    ("Angel One", "https://www.angelone.in/careers", "generic", "india-fintech", ["in"]),
    ("INDmoney", "https://www.indmoney.com/careers", "generic", "india-fintech", ["in"]),
    ("Smallcase", "https://www.smallcase.com/careers", "generic", "india-fintech", ["in"]),
    ("Dhan", "https://dhan.co/careers", "generic", "india-fintech", ["in"]),
    ("BharatPe", "https://bharatpe.com/careers", "generic", "india-fintech", ["in"]),
    ("Pine Labs", "https://www.pinelabs.com/careers", "generic", "india-fintech", ["in"]),
    ("Cashfree Payments", "https://www.cashfree.com/careers", "generic", "india-fintech", ["in"]),
    ("Juspay", "https://juspay.in/careers", "generic", "india-fintech", ["in"]),
    ("PayU India", "https://corporate.payu.com/careers", "generic", "india-fintech", ["in"]),
    ("BillDesk", "https://www.billdesk.com/web/careers", "generic", "india-fintech", ["in"]),
    ("MobiKwik", "https://www.mobikwik.com/careers", "generic", "india-fintech", ["in"]),
    ("Slice", "https://www.sliceit.com/careers", "generic", "india-fintech", ["in"]),
    ("Jupiter", "https://jupiter.money/careers", "generic", "india-fintech", ["in"]),
    ("Fi Money", "https://fi.money/careers", "generic", "india-fintech", ["in"]),
    ("Niyo", "https://goniyo.com/careers", "generic", "india-fintech", ["in"]),
    ("OneCard", "https://www.getonecard.app/careers", "generic", "india-fintech", ["in"]),
    ("Uni Cards", "https://www.uni.cards/careers", "generic", "india-fintech", ["in"]),
    ("PolicyBazaar", "https://www.policybazaar.com/careers", "generic", "india-fintech", ["in"]),
    ("ACKO", "https://www.acko.com/careers", "generic", "india-fintech", ["in"]),
    ("Digit Insurance", "https://www.godigit.com/careers", "generic", "india-fintech", ["in"]),
    ("Turtlemint", "https://www.turtlemint.com/careers", "generic", "india-fintech", ["in"]),
    ("Lendingkart", "https://www.lendingkart.com/careers", "generic", "india-fintech", ["in"]),
    ("KreditBee", "https://www.kreditbee.in/careers", "generic", "india-fintech", ["in"]),
    ("Navi", "https://navi.com/careers", "generic", "india-fintech", ["in"]),
    ("Moneyview", "https://moneyview.in/careers", "generic", "india-fintech", ["in"]),
    ("Fibe", "https://www.fibe.in/careers", "generic", "india-fintech", ["in"]),
    ("Perfios", "https://www.perfios.com/careers", "generic", "india-fintech", ["in"]),
    ("Setu", "https://setu.co/careers", "generic", "india-fintech", ["in"]),
    ("Decentro", "https://decentro.tech/careers", "generic", "india-fintech", ["in"]),
    ("Zeta", "https://www.zeta.tech/careers", "generic", "india-fintech", ["in"]),
    ("ClearTax (Clear)", "https://cleartax.in/s/careers", "generic", "india-fintech", ["in"]),
    ("RazorpayX", "https://razorpay.com/jobs", "generic", "india-fintech", ["in"]),
    ("CoinDCX", "https://coindcx.com/careers", "generic", "india-fintech", ["in"]),
    ("CoinSwitch", "https://coinswitch.co/careers", "generic", "india-fintech", ["in"]),
    ("Mudrex", "https://mudrex.com/careers", "generic", "india-fintech", ["in"]),
    ("Arcesium", "https://boards.greenhouse.io/arcesium", "greenhouse", "india-fintech", ["in"]),
    ("Khatabook", "https://khatabook.com/careers", "generic", "india-fintech", ["in"]),
    ("OkCredit", "https://okcredit.in/careers", "generic", "india-fintech", ["in"]),

    # ── India SaaS & Product Startups (50) ───────────────────────────────────
    ("Postman", "https://boards.greenhouse.io/postman", "greenhouse", "india-saas-tech", ["in", "global"]),
    ("BrowserStack", "https://www.browserstack.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Freshworks", "https://www.freshworks.com/company/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Zoho", "https://www.zoho.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Chargebee", "https://www.chargebee.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Hasura", "https://hasura.io/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Druva", "https://www.druva.com/about/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Icertis", "https://www.icertis.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Darwinbox", "https://darwinbox.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Whatfix", "https://whatfix.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Mindtickle", "https://www.mindtickle.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Sprinklr", "https://www.sprinklr.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("CleverTap", "https://clevertap.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("MoEngage", "https://www.moengage.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("WebEngage", "https://webengage.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Gupshup", "https://www.gupshup.io/careers", "generic", "india-saas-tech", ["in"]),
    ("Yellow.ai", "https://yellow.ai/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Haptik", "https://www.haptik.ai/careers", "generic", "india-saas-tech", ["in"]),
    ("Uniphore", "https://www.uniphore.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Sarvam AI", "https://www.sarvam.ai/careers", "generic", "india-saas-tech", ["in"]),
    ("Krutrim", "https://www.olakrutrim.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Hevo Data", "https://hevodata.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Atlan", "https://atlan.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Acceldata", "https://www.acceldata.io/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Innovaccer", "https://innovaccer.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Zenoti", "https://www.zenoti.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("LeadSquared", "https://www.leadsquared.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Amagi", "https://www.amagi.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Sirion", "https://www.sirion.ai/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("FarEye", "https://fareye.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Locus", "https://locus.sh/careers", "generic", "india-saas-tech", ["in"]),
    ("Wingify", "https://wingify.com/careers", "generic", "india-saas-tech", ["in"]),
    ("VWO", "https://vwo.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Appsmith", "https://www.appsmith.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("ToolJet", "https://www.tooljet.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Chatwoot", "https://www.chatwoot.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Cal.com", "https://cal.com/jobs", "generic", "india-saas-tech", ["global"]),
    ("LambdaTest", "https://www.lambdatest.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("TestSigma", "https://testsigma.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Signzy", "https://www.signzy.com/careers", "generic", "india-saas-tech", ["in"]),
    ("HyperVerge", "https://hyperverge.co/careers", "generic", "india-saas-tech", ["in"]),
    ("Observe.AI", "https://www.observe.ai/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("HighRadius", "https://www.highradius.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Tekion", "https://tekion.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Gainsight", "https://www.gainsight.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("FourKites", "https://www.fourkites.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("Zaggle", "https://www.zaggle.in/careers", "generic", "india-saas-tech", ["in"]),
    ("Kissflow", "https://kissflow.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Facilio", "https://facilio.com/careers", "generic", "india-saas-tech", ["in", "global"]),
    ("GoJek", "https://jobs.lever.co/gojek", "lever", "india-saas-tech", ["in", "sg"]),

    # ── India Engineering Centers & Consultancies (55) ───────────────────────
    ("Konrad", "https://www.konrad.com/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Thoughtworks", "https://www.thoughtworks.com/careers/jobs", "generic", "india-engineering-centers", ["in", "global"]),
    ("Atlassian", "https://www.atlassian.com/company/careers/all-jobs", "generic", "india-engineering-centers", ["in", "global"]),
    ("Uber", "https://www.uber.com/in/en/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Microsoft", "https://careers.microsoft.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Google", "https://www.google.com/about/careers/applications/jobs/results", "generic", "india-engineering-centers", ["in", "global"]),
    ("Amazon", "https://www.amazon.jobs", "generic", "india-engineering-centers", ["in", "global"]),
    ("Adobe", "https://careers.adobe.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Intuit", "https://www.intuit.com/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Salesforce", "https://careers.salesforce.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("ServiceNow", "https://careers.servicenow.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Workday", "https://www.workday.com/en-us/company/careers.html", "generic", "india-engineering-centers", ["in", "global"]),
    ("Oracle", "https://careers.oracle.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("SAP", "https://jobs.sap.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Cisco", "https://jobs.cisco.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("VMware (Broadcom)", "https://careers.broadcom.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("NVIDIA", "https://www.nvidia.com/en-us/about-nvidia/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Qualcomm", "https://careers.qualcomm.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("AMD", "https://careers.amd.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Intel", "https://jobs.intel.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Texas Instruments", "https://careers.ti.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Samsung Research", "https://www.samsung.com/in/about-us/careers", "generic", "india-engineering-centers", ["in"]),
    ("Walmart Global Tech", "https://careers.walmart.com/technology", "generic", "india-engineering-centers", ["in", "global"]),
    ("Target in India", "https://india.target.com/careers", "generic", "india-engineering-centers", ["in"]),
    ("Lowe's India", "https://talent.lowes.com", "generic", "india-engineering-centers", ["in"]),
    ("Expedia Group", "https://careers.expediagroup.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Booking.com", "https://jobs.booking.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Airbnb", "https://careers.airbnb.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("LinkedIn", "https://careers.linkedin.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("PayPal", "https://careers.pypl.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Visa", "https://corporate.visa.com/en/careers.html", "generic", "india-engineering-centers", ["in", "global"]),
    ("Mastercard", "https://careers.mastercard.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("American Express", "https://www.americanexpress.com/en-us/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Goldman Sachs", "https://www.goldmansachs.com/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("JPMorgan Chase", "https://careers.jpmorgan.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Morgan Stanley", "https://www.morganstanley.com/people-opportunities", "generic", "india-engineering-centers", ["in", "global"]),
    ("D. E. Shaw India", "https://www.deshawindia.com/careers", "generic", "india-engineering-centers", ["in"]),
    ("Tower Research", "https://www.tower-research.com/open-positions", "generic", "india-engineering-centers", ["in", "global"]),
    ("Nutanix", "https://www.nutanix.com/company/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Cohesity", "https://www.cohesity.com/company/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Rubrik", "https://www.rubrik.com/company/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Palo Alto Networks", "https://jobs.paloaltonetworks.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("CrowdStrike", "https://www.crowdstrike.com/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Zscaler", "https://www.zscaler.com/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Okta", "https://www.okta.com/company/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Twilio", "https://www.twilio.com/en-us/company/jobs", "generic", "india-engineering-centers", ["in", "global"]),
    ("Confluent", "https://careers.confluent.io", "generic", "india-engineering-centers", ["in", "global"]),
    ("MongoDB", "https://www.mongodb.com/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Elastic", "https://www.elastic.co/about/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("EPAM Systems", "https://www.epam.com/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Publicis Sapient", "https://careers.publicissapient.com", "generic", "india-engineering-centers", ["in", "global"]),
    ("Nagarro", "https://www.nagarro.com/en/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("GlobalLogic", "https://www.globallogic.com/careers", "generic", "india-engineering-centers", ["in", "global"]),
    ("Persistent Systems", "https://www.persistent.com/careers", "generic", "india-engineering-centers", ["in"]),
    ("LTIMindtree", "https://www.ltimindtree.com/careers", "generic", "india-engineering-centers", ["in"]),

    # ── Global AI, Cloud & Remote Tech (55) ──────────────────────────────────
    ("Stripe", "https://boards.greenhouse.io/stripe", "greenhouse", "global-ai-devtools", ["global"]),
    ("Figma", "https://boards.greenhouse.io/figma", "greenhouse", "global-ai-devtools", ["global"]),
    ("Vercel", "https://jobs.lever.co/vercel", "lever", "global-ai-devtools", ["global"]),
    ("Supabase", "https://boards.greenhouse.io/supabase", "greenhouse", "global-ai-devtools", ["global"]),
    ("Linear", "https://jobs.ashbyhq.com/linear", "ashby", "global-ai-devtools", ["global"]),
    ("OpenAI", "https://jobs.ashbyhq.com/openai", "ashby", "global-ai-devtools", ["global"]),
    ("Anthropic", "https://boards.greenhouse.io/anthropic", "greenhouse", "global-ai-devtools", ["global"]),
    ("Mistral AI", "https://jobs.lever.co/mistral", "lever", "global-ai-devtools", ["global"]),
    ("Hugging Face", "https://apply.workable.com/huggingface", "generic", "global-ai-devtools", ["global"]),
    ("Cohere", "https://jobs.lever.co/cohere", "lever", "global-ai-devtools", ["global"]),
    ("Perplexity", "https://jobs.ashbyhq.com/perplexity", "ashby", "global-ai-devtools", ["global"]),
    ("Scale AI", "https://boards.greenhouse.io/scaleai", "greenhouse", "global-ai-devtools", ["global"]),
    ("Databricks", "https://boards.greenhouse.io/databricks", "greenhouse", "global-ai-devtools", ["global"]),
    ("Snowflake", "https://careers.snowflake.com", "generic", "global-ai-devtools", ["global"]),
    ("dbt Labs", "https://boards.greenhouse.io/dbtlabsinc", "greenhouse", "global-ai-devtools", ["global"]),
    ("Airbyte", "https://jobs.ashbyhq.com/airbyte", "ashby", "global-ai-devtools", ["global"]),
    ("Fivetran", "https://boards.greenhouse.io/fivetran", "greenhouse", "global-ai-devtools", ["global"]),
    ("Cloudflare", "https://boards.greenhouse.io/cloudflare", "greenhouse", "global-ai-devtools", ["global"]),
    ("Datadog", "https://careers.datadoghq.com", "generic", "global-ai-devtools", ["global"]),
    ("Grafana Labs", "https://boards.greenhouse.io/grafanalabs", "greenhouse", "global-ai-devtools", ["global"]),
    ("HashiCorp", "https://www.hashicorp.com/careers", "generic", "global-ai-devtools", ["global"]),
    ("GitLab", "https://about.gitlab.com/jobs", "generic", "global-ai-devtools", ["global"]),
    ("GitHub", "https://www.github.careers", "generic", "global-ai-devtools", ["global"]),
    ("Tailscale", "https://boards.greenhouse.io/tailscale", "greenhouse", "global-ai-devtools", ["global"]),
    ("Retool", "https://boards.greenhouse.io/retool", "greenhouse", "global-ai-devtools", ["global"]),
    ("PostHog", "https://jobs.ashbyhq.com/posthog", "ashby", "global-ai-devtools", ["global"]),
    ("Sentry", "https://boards.greenhouse.io/sentry", "greenhouse", "global-ai-devtools", ["global"]),
    ("Notion", "https://jobs.ashbyhq.com/notion", "ashby", "global-ai-devtools", ["global"]),
    ("Raycast", "https://jobs.ashbyhq.com/raycast", "ashby", "global-ai-devtools", ["global"]),
    ("Loom", "https://www.loom.com/careers", "generic", "global-ai-devtools", ["global"]),
    ("Discord", "https://boards.greenhouse.io/discord", "greenhouse", "global-ai-devtools", ["global"]),
    ("Reddit", "https://boards.greenhouse.io/reddit", "greenhouse", "global-ai-devtools", ["global"]),
    ("Dropbox", "https://jobs.dropbox.com", "generic", "global-ai-devtools", ["global"]),
    ("Spotify", "https://www.lifeatspotify.com/jobs", "generic", "global-ai-devtools", ["global"]),
    ("Shopify", "https://www.shopify.com/careers", "generic", "global-ai-devtools", ["global"]),
    ("Canva", "https://www.lifeatcanva.com/en/jobs", "generic", "global-ai-devtools", ["global"]),
    ("Airtable", "https://boards.greenhouse.io/airtable", "greenhouse", "global-ai-devtools", ["global"]),
    ("Asana", "https://boards.greenhouse.io/asana", "greenhouse", "global-ai-devtools", ["global"]),
    ("ClickUp", "https://jobs.lever.co/clickup", "lever", "global-ai-devtools", ["global"]),
    ("Zapier", "https://zapier.com/jobs", "generic", "global-ai-devtools", ["global"]),
    ("Deel", "https://jobs.ashbyhq.com/deel", "ashby", "global-ai-devtools", ["global"]),
    ("Remote.com", "https://remote.com/careers", "generic", "global-ai-devtools", ["global"]),
    ("Oyster HR", "https://www.oysterhr.com/careers", "generic", "global-ai-devtools", ["global"]),
    ("Ramp", "https://jobs.ashbyhq.com/ramp", "ashby", "global-ai-devtools", ["global"]),
    ("Brex", "https://boards.greenhouse.io/brex", "greenhouse", "global-ai-devtools", ["global"]),
    ("Plaid", "https://jobs.lever.co/plaid", "lever", "global-ai-devtools", ["global"]),
    ("Mercury", "https://boards.greenhouse.io/mercury", "greenhouse", "global-ai-devtools", ["global"]),
    ("Rippling", "https://www.rippling.com/careers", "generic", "global-ai-devtools", ["global"]),
    ("Gusto", "https://boards.greenhouse.io/gusto", "greenhouse", "global-ai-devtools", ["global"]),
    ("Faire", "https://boards.greenhouse.io/faire", "greenhouse", "global-ai-devtools", ["global"]),
    ("Instacart", "https://instacart.careers", "generic", "global-ai-devtools", ["global"]),
    ("DoorDash", "https://careers.doordash.com", "generic", "global-ai-devtools", ["global"]),
    ("Coinbase", "https://boards.greenhouse.io/coinbase", "greenhouse", "global-ai-devtools", ["global"]),
    ("Kraken", "https://jobs.lever.co/kraken", "lever", "global-ai-devtools", ["global"]),
    ("Automattic", "https://automattic.com/work-with-us", "generic", "global-ai-devtools", ["global"]),
]

CATALOG: list[CareerPageEntry] = [
    CareerPageEntry(url=url, company=company, ats=ats, package=pkg, regions=regions)
    for company, url, ats, pkg, regions in _RAW_ENTRIES
]


def get_catalog_packages() -> list[dict]:
    """Return package metadata with live entry counts."""
    counts: dict[str, int] = {}
    for entry in CATALOG:
        counts[entry.package] = counts.get(entry.package, 0) + 1
    return [{**pkg, "count": counts.get(pkg["id"], 0)} for pkg in CAREER_PACKAGES]


def get_catalog_urls(
    user_regions: list[str] | None = None,
    selected_packages: list[str] | None = None,
) -> list[str]:
    """
    Return catalog URLs matching selected_packages and user_regions.
    If selected_packages is None, defaults to all region-matching packages so
    every user automatically gets the predefined catalog out of the box.
    """
    pkg_set = set(selected_packages) if selected_packages is not None else None
    urls: list[str] = []
    seen: set[str] = set()
    for entry in CATALOG:
        if pkg_set is not None and entry.package not in pkg_set:
            continue
        if user_regions is not None and entry.regions is not None:
            if not any(r in entry.regions or r == "global" for r in user_regions + ["global"] if r in entry.regions):
                # Keep global entries and entries matching user_regions
                if "global" not in entry.regions and not any(r in entry.regions for r in user_regions):
                    continue
        if entry.url not in seen:
            seen.add(entry.url)
            urls.append(entry.url)
    return urls
