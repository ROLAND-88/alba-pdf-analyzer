"""Unit tests for alba-pdf-analyzer main module."""

import io
import os
import tempfile
from unittest.mock import MagicMock, patch

import fitz
import pytest

from main import app, is_page_color


@pytest.fixture
def client():
    """Create a Flask test client."""
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


# ---------------------------------------------------------------------------
# Tests for is_page_color
# ---------------------------------------------------------------------------


class TestIsPageColor:
    """Tests for the is_page_color helper function."""

    def _create_pdf_with_page(self, width=200, height=200, color=None):
        """Helper: create a single-page PDF and return the first page object.

        If color is None the page is left white (grayscale).
        color should be an (r, g, b) tuple in 0-1 range.
        """
        doc = fitz.open()
        page = doc.new_page(width=width, height=height)
        if color is not None:
            rect = fitz.Rect(0, 0, width, height)
            shape = page.new_shape()
            shape.draw_rect(rect)
            shape.finish(fill=color, color=color)
            shape.commit()
        return doc, page

    def test_white_page_is_not_color(self):
        """A plain white page should not be detected as color."""
        doc, page = self._create_pdf_with_page()
        assert is_page_color(page) is False
        doc.close()

    def test_fully_colored_page_is_color(self):
        """A page filled entirely with a saturated color should be detected."""
        doc, page = self._create_pdf_with_page(color=(1, 0, 0))  # red
        assert is_page_color(page) is True
        doc.close()

    def test_green_page_is_color(self):
        """Green fill should be detected as color."""
        doc, page = self._create_pdf_with_page(color=(0, 1, 0))
        assert is_page_color(page) is True
        doc.close()

    def test_blue_page_is_color(self):
        """Blue fill should be detected as color."""
        doc, page = self._create_pdf_with_page(color=(0, 0, 1))
        assert is_page_color(page) is True
        doc.close()

    def test_gray_page_is_not_color(self):
        """A gray page (equal R, G, B) should not be detected as color."""
        doc, page = self._create_pdf_with_page(color=(0.5, 0.5, 0.5))
        assert is_page_color(page) is False
        doc.close()

    def test_black_page_is_not_color(self):
        """A black page should not be detected as color."""
        doc, page = self._create_pdf_with_page(color=(0, 0, 0))
        assert is_page_color(page) is False
        doc.close()

    def test_small_color_region_below_threshold(self):
        """A tiny color patch on a white page should not trigger detection."""
        doc = fitz.open()
        page = doc.new_page(width=200, height=200)
        # Draw a very small colored rectangle (< 2% of the page)
        rect = fitz.Rect(0, 0, 5, 5)
        shape = page.new_shape()
        shape.draw_rect(rect)
        shape.finish(fill=(1, 0, 0), color=(1, 0, 0))
        shape.commit()
        assert is_page_color(page) is False
        doc.close()

    def test_large_color_region_above_threshold(self):
        """A large color patch covering >2% should trigger detection."""
        doc = fitz.open()
        page = doc.new_page(width=100, height=100)
        # Fill ~25% of the page with red
        rect = fitz.Rect(0, 0, 50, 50)
        shape = page.new_shape()
        shape.draw_rect(rect)
        shape.finish(fill=(1, 0, 0), color=(1, 0, 0))
        shape.commit()
        assert is_page_color(page) is True
        doc.close()


# ---------------------------------------------------------------------------
# Tests for /health endpoint
# ---------------------------------------------------------------------------


class TestHealthEndpoint:
    """Tests for the /health endpoint."""

    def test_health_returns_ok(self, client):
        """GET /health should return status ok."""
        response = client.get("/health")
        assert response.status_code == 200
        data = response.get_json()
        assert data == {"status": "ok"}

    def test_health_method_not_allowed(self, client):
        """POST /health should return 405."""
        response = client.post("/health")
        assert response.status_code == 405


# ---------------------------------------------------------------------------
# Tests for /analyser endpoint
# ---------------------------------------------------------------------------


def _make_pdf_bytes(pages_colors=None):
    """Create a PDF in memory and return its bytes.

    pages_colors: list of (r, g, b) tuples or None per page.
    None means a white page.
    """
    if pages_colors is None:
        pages_colors = [None]
    doc = fitz.open()
    for color in pages_colors:
        page = doc.new_page(width=200, height=200)
        if color is not None:
            rect = fitz.Rect(0, 0, 200, 200)
            shape = page.new_shape()
            shape.draw_rect(rect)
            shape.finish(fill=color, color=color)
            shape.commit()
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


class TestAnalyserEndpoint:
    """Tests for the /analyser endpoint."""

    def test_no_file_returns_400(self, client):
        """POST without a file should return 400."""
        response = client.post("/analyser")
        assert response.status_code == 400
        data = response.get_json()
        assert "error" in data

    def test_non_pdf_returns_400(self, client):
        """Uploading a non-PDF file should return 400."""
        data = {"fichier": (io.BytesIO(b"not a pdf"), "test.txt", "text/plain")}
        response = client.post(
            "/analyser", data=data, content_type="multipart/form-data"
        )
        assert response.status_code == 400
        json_data = response.get_json()
        assert "error" in json_data

    def test_file_too_large_returns_400(self, client):
        """Uploading a file > 20 MB should return 400."""
        # Create a fake PDF content_type but large payload
        large_content = b"%PDF-" + b"x" * (21 * 1024 * 1024)
        data = {
            "fichier": (
                io.BytesIO(large_content),
                "large.pdf",
                "application/pdf",
            )
        }
        response = client.post(
            "/analyser", data=data, content_type="multipart/form-data"
        )
        assert response.status_code == 400
        json_data = response.get_json()
        assert "error" in json_data
        assert "lourd" in json_data["error"] or "20" in json_data["error"]

    def test_valid_pdf_all_white_pages(self, client):
        """A valid PDF with only white pages should return 0 color pages."""
        pdf_bytes = _make_pdf_bytes([None, None, None])
        data = {
            "fichier": (
                io.BytesIO(pdf_bytes),
                "white.pdf",
                "application/pdf",
            )
        }
        response = client.post(
            "/analyser", data=data, content_type="multipart/form-data"
        )
        assert response.status_code == 200
        json_data = response.get_json()
        assert json_data["nb_pages"] == 3
        assert json_data["nb_pages_couleur"] == 0

    def test_valid_pdf_all_color_pages(self, client):
        """A valid PDF with color pages should detect them all."""
        pdf_bytes = _make_pdf_bytes([(1, 0, 0), (0, 1, 0)])
        data = {
            "fichier": (
                io.BytesIO(pdf_bytes),
                "color.pdf",
                "application/pdf",
            )
        }
        response = client.post(
            "/analyser", data=data, content_type="multipart/form-data"
        )
        assert response.status_code == 200
        json_data = response.get_json()
        assert json_data["nb_pages"] == 2
        assert json_data["nb_pages_couleur"] == 2

    def test_valid_pdf_mixed_pages(self, client):
        """A PDF with mixed pages should correctly count color pages."""
        pdf_bytes = _make_pdf_bytes([None, (1, 0, 0), None, (0, 0, 1)])
        data = {
            "fichier": (
                io.BytesIO(pdf_bytes),
                "mixed.pdf",
                "application/pdf",
            )
        }
        response = client.post(
            "/analyser", data=data, content_type="multipart/form-data"
        )
        assert response.status_code == 200
        json_data = response.get_json()
        assert json_data["nb_pages"] == 4
        assert json_data["nb_pages_couleur"] == 2

    def test_valid_pdf_single_page(self, client):
        """A single-page PDF should work correctly."""
        pdf_bytes = _make_pdf_bytes([(0.8, 0.2, 0.1)])
        data = {
            "fichier": (
                io.BytesIO(pdf_bytes),
                "single.pdf",
                "application/pdf",
            )
        }
        response = client.post(
            "/analyser", data=data, content_type="multipart/form-data"
        )
        assert response.status_code == 200
        json_data = response.get_json()
        assert json_data["nb_pages"] == 1
        assert json_data["nb_pages_couleur"] == 1

    def test_analyser_get_not_allowed(self, client):
        """GET /analyser should return 405."""
        response = client.get("/analyser")
        assert response.status_code == 405

    def test_analyser_cleans_up_temp_file(self, client):
        """After processing, the temp file should be removed."""
        pdf_bytes = _make_pdf_bytes([None])
        data = {
            "fichier": (
                io.BytesIO(pdf_bytes),
                "cleanup.pdf",
                "application/pdf",
            )
        }
        with patch("main.os.unlink") as mock_unlink:
            response = client.post(
                "/analyser", data=data, content_type="multipart/form-data"
            )
            assert response.status_code == 200
            mock_unlink.assert_called_once()

    def test_analyser_handles_exception(self, client):
        """If fitz.open raises, endpoint should return 500."""
        pdf_bytes = _make_pdf_bytes([None])
        data = {
            "fichier": (
                io.BytesIO(pdf_bytes),
                "error.pdf",
                "application/pdf",
            )
        }
        with patch("main.fitz.open", side_effect=RuntimeError("corrupt PDF")):
            response = client.post(
                "/analyser", data=data, content_type="multipart/form-data"
            )
            assert response.status_code == 500
            json_data = response.get_json()
            assert "error" in json_data
