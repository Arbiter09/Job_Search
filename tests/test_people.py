from urllib.parse import unquote_plus

from atspoll.people import contacts_from_job, format_person, people_search_urls


def test_greenhouse_user_object_becomes_name_and_email():
    rec, hm = contacts_from_job(metadata=[
        {"name": "Recruiter", "value": {
            "name": "Nick Beaulac", "email": "n.beaulac@celonis.com",
        }},
        {"name": "Hiring Manager", "value": {
            "name": "Kavita Sharma", "email": "kavita.sharma@kodiak.ai",
        }},
        {"name": "Recruiting Org", "value": ["AI Tutor"]},
        {"name": "Recruiting Start Date", "value": "2026-05-04"},
    ])
    assert rec == "Nick Beaulac (n.beaulac@celonis.com)"
    assert hm == "Kavita Sharma (kavita.sharma@kodiak.ai)"


def test_doordash_style_title_string_keeps_the_person():
    rec, hm = contacts_from_job(metadata=[
        {"name": "Hiring Manager with Job Title",
         "value": "Gary Biscoe (Gary Biscoe) - Senior Manager, Inside Sales"},
    ])
    assert rec is None
    assert hm == "Gary Biscoe"


def test_inherited_title_string_still_keeps_the_person():
    _, hm = contacts_from_job(metadata=[{
        "name": "Hiring Manager with Job Title",
        "value": "Rohit Raghunathan (Inherited) - Director, Engineering",
    }])
    assert hm == "Rohit Raghunathan"
    _, hm = contacts_from_job(metadata=[{
        "name": "Hiring Manager with Job Title",
        "value": "Regional Outside (Ryan Mosher) - Senior Manager, Emerging Markets",
    }])
    assert hm == "Ryan Mosher"


def test_body_text_only_fires_when_a_person_is_named():
    rec, hm = contacts_from_job(text=(
        "The recruiter for this role is Jane Doe. "
        "Hiring manager: John Smith."
    ))
    assert rec == "Jane Doe"
    assert hm == "John Smith"


def test_interview_stage_and_your_recruiter_are_not_people():
    rec, hm = contacts_from_job(text=(
        "Please inform your recruiter. Hiring Manager Screen: 30 min. "
        "Hiring Manager Interview [30m]: Chat with the hiring manager."
    ))
    assert rec is None
    assert hm is None


def test_metadata_wins_over_body_text():
    rec, hm = contacts_from_job(
        metadata=[{"name": "Recruiter", "value": {"name": "Ada Lovelace"}}],
        text="The recruiter for this role is Jane Doe.",
    )
    assert rec == "Ada Lovelace"
    assert hm is None


def test_empty_values_are_skipped():
    assert format_person(None) is None
    assert format_person("") is None
    assert format_person([]) is None
    assert contacts_from_job(metadata=[{"name": "Recruiter", "value": None}]) == (
        None, None)


def test_people_search_urls_scope_to_company_city_function_and_specialty():
    urls = people_search_urls(
        company="Flexport",
        title="Software Engineer I, Platform",
        location="San Francisco, California, United States",
        department="Engineering",
        early_career_tag="TIER_1_EXPLICIT",
    )
    linkedin = unquote_plus(urls["linkedin"])
    google = unquote_plus(urls["google"])
    assert "linkedin.com/search/results/people" in linkedin
    assert "titleFreeText=Recruiter" in linkedin
    assert "Flexport" in linkedin
    assert "San Francisco" in linkedin
    assert "Engineering" in linkedin
    assert "Platform" in linkedin
    assert "early career" in linkedin
    assert "site:linkedin.com/in" in google
    assert '"Flexport"' in google
    assert "university recruiter" in google
    assert "San Francisco" in google
    assert "Platform" in google


def test_people_search_skips_remote_and_uses_engineering_from_title():
    urls = people_search_urls(
        company="Acme",
        title="Associate Software Engineer",
        location="Remote, United States",
        early_career_tag="TIER_3_UNTITLED",
    )
    linkedin = unquote_plus(urls["linkedin"])
    google = unquote_plus(urls["google"])
    assert "Remote" not in linkedin
    assert "Engineering" in linkedin
    assert "early career" not in linkedin
    assert "technical recruiter" in google
