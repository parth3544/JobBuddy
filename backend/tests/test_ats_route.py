"""
Integration tests for the public no-login POST /ats/check endpoint.

Runs inside the api container (where FastAPI, slowapi, and pypdf are installed):
    docker compose exec -T api python -m unittest tests/test_ats_route.py -v
"""
import io
import unittest

try:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.limiter import limiter
    HAS_FASTAPI = True
except ModuleNotFoundError:
    HAS_FASTAPI = False


SAMPLE_TEXT = """
Parth Bajaj
parth@example.com | +1 555-123-4567 | San Francisco, CA
linkedin.com/in/parthbajaj

SUMMARY
Backend engineer with 6+ years of Python and FastAPI experience.

SKILLS
Python, FastAPI, PostgreSQL, Docker, Kubernetes, Redis

EXPERIENCE
Senior Backend Engineer | Acme Corp | 2020 - 2026
- Built high-throughput FastAPI APIs serving 10,000 req/s and reduced latency by 35%
- Automated deployments with Docker and Kubernetes

EDUCATION
B.S. Computer Science | 2016 - 2020
""".strip()


@unittest.skipUnless(HAS_FASTAPI, "FastAPI runtime deps not installed in this Python env")
class TestPublicATSRoute(unittest.TestCase):
    def setUp(self):
        limiter.reset()
        self.client = TestClient(app)

    def test_post_ats_check_succeeds_without_auth_header(self):
        resp = self.client.post(
            "/ats/check",
            data={
                "resume_text": SAMPLE_TEXT,
                "job_description": "Seeking Senior Backend Engineer with Python, FastAPI, PostgreSQL, and Terraform.",
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["mode"], "jd_match")
        self.assertGreaterEqual(body["overall_score"], 50)
        self.assertIn("Python", body["matched_keywords"])
        self.assertIn("Terraform", body["missing_keywords"])
        self.assertEqual(len(body["pillars"]), 5)

    def test_post_ats_check_rejects_short_or_missing_resume(self):
        resp_empty = self.client.post("/ats/check", data={})
        self.assertIn(resp_empty.status_code, (400, 422))

        resp_short = self.client.post("/ats/check", data={"resume_text": "too short"})
        self.assertEqual(resp_short.status_code, 422)

    def test_post_ats_check_rejects_non_pdf_file(self):
        resp = self.client.post(
            "/ats/check",
            files={"file": ("resume.txt", b"plain text content" * 10, "text/plain")},
        )
        self.assertEqual(resp.status_code, 400)

    def test_post_ats_check_accepts_pdf_upload(self):
        # Build a tiny valid 1-page PDF using pypdf/reportlab-free minimal PDF stream
        pdf_bytes = _build_minimal_pdf(
            "Parth Bajaj parth@example.com 555-123-4567 "
            "SKILLS Python FastAPI PostgreSQL Docker "
            "EXPERIENCE Built APIs 2020 - 2025 reducing latency by 30%"
        )
        resp = self.client.post(
            "/ats/check",
            files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["mode"], "general_audit")
        self.assertEqual(body["parsed_summary"]["page_count"], 1)

    def test_post_ats_check_enforces_20_per_minute_rate_limit(self):
        for _ in range(20):
            r = self.client.post("/ats/check", data={"resume_text": SAMPLE_TEXT})
            self.assertEqual(r.status_code, 200)
        r_limited = self.client.post("/ats/check", data={"resume_text": SAMPLE_TEXT})
        self.assertEqual(r_limited.status_code, 429)


def _build_minimal_pdf(text: str) -> bytes:
    """Create a minimal single-page PDF with selectable Helvetica text."""
    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 11 Tf 40 740 Td ({safe_text}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for obj in objs:
        offsets.append(out.tell())
        out.write(obj)
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.write(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return out.getvalue()


if __name__ == "__main__":
    unittest.main()
