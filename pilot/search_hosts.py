"""Search routing for the ATS families in the expanded pilot."""

SEARCH_SITES = {
    "Ashby": ("jobs.ashbyhq.com",),
    "Greenhouse": ("job-boards.greenhouse.io", "boards.greenhouse.io"),
    "Workable": ("apply.workable.com",),
    "JazzHR": ("applytojob.com",),
    "Lever": ("jobs.lever.co", "jobs.eu.lever.co"),
    "Teamtailor": ("teamtailor.com",),
    "Breezy HR": ("breezy.hr",),
    "Zoho Recruit": ("zohorecruit.com", "zohorecruit.eu"),
    "Workday": ("myworkdayjobs.com", "myworkdaysite.com"),
    "Oracle Careers": ("careers.oracle.com",),
    "SmartRecruiters": ("jobs.smartrecruiters.com", "careers.smartrecruiters.com"),
    "BambooHR": ("bamboohr.com",),
    "Recruitee": ("recruitee.com",),
    "Taleo": ("taleo.net",),
    "Oracle Recruiting Cloud": ("oraclecloud.com",),
    "SAP SuccessFactors": ("successfactors.com", "successfactors.eu", "sapsf.com"),
    "Pinpoint": ("pinpointhq.com",),
    "Personio": ("jobs.personio.com", "jobs.personio.de"),
    "Homerun": ("homerun.co",),
    "Rippling": ("ats.rippling.com",),
}
PROVIDERS = tuple(SEARCH_SITES)


def build_queries():
    for ats, domains in SEARCH_SITES.items():
        selector = " OR ".join(f"site:{domain}" for domain in domains)
        if len(domains) > 1:
            selector = f"({selector})"
        if ats == "Oracle Recruiting Cloud":
            selector += " inurl:CandidateExperience"
        if ats == "BambooHR":
            selector += " inurl:careers -site:www.bamboohr.com"
        if ats == "Recruitee":
            selector += " inurl:o"
        if ats == "Taleo":
            selector += " inurl:careersection"
        yield f"{selector} (Kenya OR Nairobi) (software OR data OR technology OR IT)"
        yield (
            f"{selector} remote (Africa OR Kenya OR EMEA OR worldwide) "
            "(engineering OR software OR data OR cloud OR cybersecurity)"
        )
