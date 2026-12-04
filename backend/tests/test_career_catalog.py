"""
Unit tests for career_page_catalog.py (250+ companies & packages) and search-param connectors.
"""
from app.worker.ats_board_scrapers import build_search_param_urls
from app.worker.career_page_catalog import CATALOG, get_catalog_packages, get_catalog_urls


def test_catalog_has_verified_unique_companies_including_key_indian_brands():
    assert len(CATALOG) >= 60
    urls = [e.url for e in CATALOG]
    assert len(urls) == len(set(urls)), "Duplicate career URLs in CATALOG"

    companies = {e.company.lower() for e in CATALOG}
    assert "meesho" in companies
    assert "groww" in companies
    assert "razorpayx" in companies
    assert "konrad" in companies
    assert "https://www.konrad.com/careers" in urls
    assert "https://boards.greenhouse.io/razorpay" not in urls


def test_catalog_packages_and_filtering():
    pkgs = get_catalog_packages()
    pkg_ids = {p["id"] for p in pkgs}
    assert {"india-unicorns", "india-fintech", "india-saas-tech", "india-engineering-centers", "global-ai-devtools"} <= pkg_ids

    fintech_urls = get_catalog_urls(user_regions=["in"], selected_packages=["india-fintech"])
    assert "https://groww.in/careers" in fintech_urls
    assert "https://razorpay.com/jobs" in fintech_urls
    assert "https://boards.greenhouse.io/stripe" not in fintech_urls

    default_in_urls = get_catalog_urls(user_regions=["in"], selected_packages=None)
    assert len(default_in_urls) >= 60


def test_build_search_param_urls_appends_keyword_query_params():
    urls = build_search_param_urls("https://www.konrad.com/careers", ["Software Developer"])
    assert "https://www.konrad.com/careers?q=Software+Developer" in urls
    assert "https://www.konrad.com/careers?search=Software+Developer" in urls
