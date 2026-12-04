"""
Unit tests for the AI agent orchestrator.

These tests cover the pure Python functions that parse LLM responses and
format field prompts — no LLM calls, no database, no external services.

Run:
    docker compose exec api pytest tests/test_agent.py -v
"""
import pytest
from app.agent.orchestrator import _parse_answer, _format_field_prompt


# ─── _format_field_prompt ─────────────────────────────────────────────────────

class TestFormatFieldPrompt:
    def test_includes_label(self):
        prompt = _format_field_prompt(
            {"label": "Years of Python experience", "field_type": "text", "options": [], "required": False}
        )
        assert "Years of Python experience" in prompt

    def test_includes_field_type(self):
        prompt = _format_field_prompt(
            {"label": "Q", "field_type": "dropdown", "options": ["A", "B"], "required": False}
        )
        assert "dropdown" in prompt

    def test_includes_options_for_dropdown(self):
        prompt = _format_field_prompt(
            {"label": "Experience", "field_type": "dropdown", "options": ["0-1", "1-3", "3-5"], "required": True}
        )
        assert "0-1" in prompt
        assert "3-5" in prompt

    def test_marks_required(self):
        prompt = _format_field_prompt(
            {"label": "Q", "field_type": "text", "options": [], "required": True}
        )
        assert "Required" in prompt or "required" in prompt.lower()

    def test_no_options_section_for_text(self):
        prompt = _format_field_prompt(
            {"label": "Name", "field_type": "text", "options": [], "required": False}
        )
        assert "Options" not in prompt


# ─── _parse_answer ────────────────────────────────────────────────────────────

class TestParseAnswer:
    """
    _parse_answer now returns (value, confidence, reasoning) tuple.
    The label is attached by the caller (_answer_via_llm → FieldAnswer).
    """
    TEXT_FIELD = {"label": "Name", "field_type": "text", "options": [], "required": True}
    DROPDOWN_FIELD = {
        "label": "Experience",
        "field_type": "dropdown",
        "options": ["0-1", "1-3", "3-5", "5+"],
        "required": True,
    }
    RADIO_FIELD = {
        "label": "Auth",
        "field_type": "radio",
        "options": ["Yes", "No"],
        "required": True,
    }
    CHECKBOX_FIELD = {
        "label": "Skills",
        "field_type": "checkbox",
        "options": ["Python", "Java", "Go"],
        "required": False,
    }

    def test_valid_json_text(self):
        value, confidence, reasoning = _parse_answer(
            '{"value": "Parth Bajaj", "confidence": 0.95, "reasoning": "Found in profile"}',
            self.TEXT_FIELD,
        )
        assert value == "Parth Bajaj"
        assert confidence == 0.95
        assert reasoning == "Found in profile"

    def test_valid_json_dropdown_in_options(self):
        value, confidence, reasoning = _parse_answer(
            '{"value": "3-5", "confidence": 0.85, "reasoning": "4 years total"}',
            self.DROPDOWN_FIELD,
        )
        assert value == "3-5"
        assert confidence == 0.85

    def test_dropdown_value_not_in_options_falls_back_to_first(self):
        value, confidence, _ = _parse_answer(
            '{"value": "invalid-option", "confidence": 0.9, "reasoning": "x"}',
            self.DROPDOWN_FIELD,
        )
        assert value == "0-1"
        assert confidence <= 0.5

    def test_dropdown_case_insensitive_match(self):
        value, confidence, _ = _parse_answer(
            '{"value": "3-5", "confidence": 0.8, "reasoning": "x"}',
            self.DROPDOWN_FIELD,
        )
        assert value == "3-5"

    def test_dropdown_corrects_case(self):
        field = {
            "label": "Q",
            "field_type": "dropdown",
            "options": ["Yes", "No"],
            "required": True,
        }
        value, _, _ = _parse_answer('{"value": "yes", "confidence": 0.9, "reasoning": "x"}', field)
        assert value == "Yes"

    def test_json_embedded_in_prose(self):
        content = 'Based on the profile: {"value": "Python developer", "confidence": 0.7, "reasoning": "resume"}'
        value, confidence, _ = _parse_answer(content, self.TEXT_FIELD)
        assert value == "Python developer"
        assert confidence == 0.7

    def test_garbage_input_returns_defaults(self):
        value, confidence, _ = _parse_answer(
            "I cannot determine this answer from the available data.", self.TEXT_FIELD
        )
        assert value == ""
        assert confidence == 0.1

    def test_empty_string_returns_defaults(self):
        value, confidence, _ = _parse_answer("", self.TEXT_FIELD)
        assert value == ""
        assert confidence == 0.1

    def test_checkbox_string_value_becomes_list(self):
        value, _, _ = _parse_answer(
            '{"value": "Python", "confidence": 0.8, "reasoning": "x"}',
            self.CHECKBOX_FIELD,
        )
        assert isinstance(value, list)
        assert "Python" in value

    def test_checkbox_list_value_preserved(self):
        value, _, _ = _parse_answer(
            '{"value": ["Python", "Go"], "confidence": 0.8, "reasoning": "x"}',
            self.CHECKBOX_FIELD,
        )
        assert isinstance(value, list)
        assert "Python" in value
        assert "Go" in value

    def test_checkbox_empty_string_becomes_empty_list(self):
        value, _, _ = _parse_answer(
            '{"value": "", "confidence": 0.1, "reasoning": "no data"}',
            self.CHECKBOX_FIELD,
        )
        assert value == []

    def test_confidence_is_float(self):
        _, confidence, _ = _parse_answer(
            '{"value": "test", "confidence": 1, "reasoning": "x"}',
            self.TEXT_FIELD,
        )
        assert isinstance(confidence, float)

    def test_json_with_markdown_code_fence(self):
        content = '```json\n{"value": "3-5", "confidence": 0.85, "reasoning": "test"}\n```'
        value, confidence, _ = _parse_answer(content, self.DROPDOWN_FIELD)
        assert isinstance(value, str)
        assert 0.0 <= confidence <= 1.0

    def test_radio_value_not_in_options_corrected(self):
        value, confidence, _ = _parse_answer(
            '{"value": "maybe", "confidence": 0.9, "reasoning": "x"}',
            self.RADIO_FIELD,
        )
        assert value == "Yes"
        assert confidence <= 0.5
