"""
Unit tests for career_page_catalog.py (live ATS boards in packages) and search-param connectors.
"""
from app.worker.ats_board_scrapers import build_search_param_urls
from app.worker.career_page_catalog import CATALOG, get_catalog_packages, get_catalog_urls


def test_catalog_has_unique_ats_boards_including_key_indian_brands():
    assert len(CATALOG) >= 60
    urls = [e.url for e in CATALOG]
    assert len(urls) == len(set(urls)), "Duplicate career URLs in CATALOG"

    companies = {e.company.lower() for e in CATALOG}
    for name in ("meesho", "groww", "razorpay", "konrad", "swiggy", "cred", "sarvam ai"):
        assert name in companies, name
    assert "https://boards.greenhouse.io/konradgroup" in urls
    assert "https://boards.greenhouse.io/razorpaysoftwareprivatelimited" in urls


def test_catalog_has_no_generic_pages():
    """Generic careers pages returned 0 jobs in a live scan; only searchable ATS boards belong here."""
    from app.worker.ats_board_scrapers import _extract_board_slug

    for e in CATALOG:
        assert e.ats in {"greenhouse", "lever", "ashby", "smartrecruiters", "workday"}, (e.company, e.ats)
        assert _extract_board_slug(e.url) is not None, (e.company, e.url)


def test_catalog_packages_and_filtering():
    pkgs = get_catalog_packages()
    pkg_ids = {p["id"] for p in pkgs}
    assert {"india-high-pay", "india-unicorns", "india-fintech", "india-saas-tech",
            "india-engineering-centers", "global-ai-devtools"} <= pkg_ids
    assert all(p["count"] > 0 for p in pkgs)

    fintech_urls = get_catalog_urls(user_regions=["in"], selected_packages=["india-fintech"])
    assert "https://boards.greenhouse.io/groww" in fintech_urls
    assert "https://boards.greenhouse.io/stripe" not in fintech_urls

    # One entry can sit in two packages (Stripe: top-paying India + global) without a duplicate URL.
    high_pay = get_catalog_urls(user_regions=["in"], selected_packages=["india-high-pay"])
    global_pkg = get_catalog_urls(user_regions=["global"], selected_packages=["global-ai-devtools"])
    assert "https://boards.greenhouse.io/stripe" in high_pay
    assert "https://boards.greenhouse.io/stripe" in global_pkg

    default_in_urls = get_catalog_urls(user_regions=["in"], selected_packages=None)
    assert len(default_in_urls) >= 60
    assert len(default_in_urls) == len(set(default_in_urls))


def test_build_search_param_urls_appends_keyword_query_params():
    urls = build_search_param_urls("https://www.konrad.com/careers", ["Software Developer"])
    assert "https://www.konrad.com/careers?q=Software+Developer" in urls
    assert "https://www.konrad.com/careers?search=Software+Developer" in urls
