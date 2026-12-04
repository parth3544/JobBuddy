"""Tests for resume-to-search-config generation."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.search_config_generator import (
    GeneratedSearchConfig,
    generate_search_config_from_resume,
)


SAMPLE_RESUME = """
Jane Doe
San Francisco, CA
jane@example.com | (555) 123-4567

Summary
Senior Backend Engineer with 6 years of experience building Python and FastAPI microservices.

Experience
2020 - 2026 Senior Software Engineer, Acme Corp
2018 - 2020 Software Engineer, Beta Inc

Skills
Python, FastAPI, PostgreSQL, Docker, Kubernetes, Redis
"""


@pytest.mark.asyncio
async def test_uses_user_gemini_key_and_normalizes_output():
    llm_settings = SimpleNamespace(
        provider="gemini",
        model_name="gemini-2.5-flash",
        encrypted_api_key="enc-user-key",
        encrypted_api_keys=None,
    )
    llm_response = SimpleNamespace(
        content=json.dumps({
            "keywords": ["Senior Backend Engineer", "Python Developer", "FastAPI", "Python Developer"],
            "location": "San Francisco, CA",
            "experience_levels": ["senior", "invalid-level", "mid"],
            "job_types": ["full-time", "bogus-type"],
        })
    )
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=llm_response)

    with (
        patch("app.services.search_config_generator.get_api_keys", return_value=["AIza-user-secret"]),
        patch("app.services.search_config_generator.get_llm", return_value=mock_llm) as get_llm_mock,
    ):
        result = await generate_search_config_from_resume(
            SAMPLE_RESUME,
            llm_settings=llm_settings,
            server_gemini_key="",
        )

    assert isinstance(result, GeneratedSearchConfig)
    assert result.keywords == ["Senior Backend Engineer", "Python Developer", "FastAPI"]
    assert result.location == "San Francisco, CA"
    assert result.experience_levels == ["senior", "mid"]
    assert result.job_types == ["full-time"]
    assert result.source == "gemini"
    assert result.model_used == "gemini-2.5-flash"
    get_llm_mock.assert_called_once_with("gemini", "AIza-user-secret", "gemini-2.5-flash")


@pytest.mark.asyncio
async def test_strips_markdown_fences_from_gemini_response():
    llm_settings = SimpleNamespace(
        provider="gemini",
        model_name="gemini-2.5-pro",
        encrypted_api_key="enc-k",
        encrypted_api_keys=None,
    )
    fenced = '```json\n{"keywords": ["Backend Engineer"], "location": "Remote", "experience_levels": ["mid"], "job_types": ["full-time"]}\n```'
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content=fenced))

    with (
        patch("app.services.search_config_generator.get_api_keys", return_value=["AIza-k"]),
        patch("app.services.search_config_generator.get_llm", return_value=mock_llm),
    ):
        result = await generate_search_config_from_resume(
            SAMPLE_RESUME, llm_settings=llm_settings, server_gemini_key=""
        )

    assert result.keywords == ["Backend Engineer"]
    assert result.location == "Remote"
    assert result.source == "gemini"


@pytest.mark.asyncio
async def test_prefers_server_gemini_key_when_user_has_no_gemini_key():
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(
        return_value=SimpleNamespace(
            content=json.dumps({
                "keywords": ["Python Engineer"],
                "location": "San Francisco, CA",
                "experience_levels": ["senior"],
                "job_types": ["full-time"],
            })
        )
    )

    with patch("app.services.search_config_generator.get_llm", return_value=mock_llm) as get_llm_mock:
        result = await generate_search_config_from_resume(
            SAMPLE_RESUME,
            llm_settings=None,
            server_gemini_key="AIza-server-default",
        )

    assert result.source == "gemini"
    assert result.model_used == "gemini-2.5-flash"
    get_llm_mock.assert_called_once_with("gemini", "AIza-server-default", "gemini-2.5-flash")


@pytest.mark.asyncio
async def test_falls_back_to_user_non_gemini_provider_when_no_gemini_key():
    llm_settings = SimpleNamespace(
        provider="openai",
        model_name="gpt-4o",
        encrypted_api_key="enc-openai",
        encrypted_api_keys=None,
    )
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(
        return_value=SimpleNamespace(
            content=json.dumps({
                "keywords": ["Backend Developer"],
                "location": "San Francisco, CA",
                "experience_levels": ["senior"],
                "job_types": ["full-time"],
            })
        )
    )

    with (
        patch("app.services.search_config_generator.get_api_keys", return_value=["sk-openai"]),
        patch("app.services.search_config_generator.get_llm", return_value=mock_llm) as get_llm_mock,
    ):
        result = await generate_search_config_from_resume(
            SAMPLE_RESUME,
            llm_settings=llm_settings,
            server_gemini_key="",
        )

    assert result.source == "openai"
    assert result.model_used == "gpt-4o"
    get_llm_mock.assert_called_once_with("openai", "sk-openai", "gpt-4o")


@pytest.mark.asyncio
async def test_falls_back_to_deterministic_parser_on_llm_error_or_no_keys():
    result = await generate_search_config_from_resume(
        SAMPLE_RESUME,
        llm_settings=None,
        server_gemini_key="",
    )

    assert result.source == "fallback"
    assert result.model_used is None
    assert len(result.keywords) >= 1
    assert result.location == "San Francisco, CA"
    assert "senior" in result.experience_levels
    assert result.job_types == ["full-time"]


@pytest.mark.asyncio
async def test_falls_back_when_llm_raises_timeout():
    llm_settings = SimpleNamespace(
        provider="gemini",
        model_name="gemini-2.5-flash",
        encrypted_api_key="enc-k",
        encrypted_api_keys=None,
    )
    mock_llm = MagicMock()
    mock_llm.ainvoke = AsyncMock(side_effect=TimeoutError("timed out"))

    with (
        patch("app.services.search_config_generator.get_api_keys", return_value=["AIza-k"]),
        patch("app.services.search_config_generator.get_llm", return_value=mock_llm),
    ):
        result = await generate_search_config_from_resume(
            SAMPLE_RESUME,
            llm_settings=llm_settings,
            server_gemini_key="",
        )

    assert result.source == "fallback"
    assert len(result.keywords) >= 1
