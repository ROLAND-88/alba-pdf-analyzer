from contextlib import contextmanager
import tempfile
import os

import fitz
from flask import jsonify


# ---------------------------------------------------------------------------
# Response helpers
# ---------------------------------------------------------------------------

def error_response(message, status_code=400):
    return jsonify({'error': message}), status_code


# ---------------------------------------------------------------------------
# Upload validation
# ---------------------------------------------------------------------------

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 Mo


def validate_pdf_upload(req, field='fichier'):
    """Return the validated upload or an ``(error_response, None)`` tuple."""
    if field not in req.files:
        return error_response('Aucun fichier reçu'), None

    upload = req.files[field]

    if upload.content_type != 'application/pdf':
        return error_response('Fichier PDF uniquement'), None

    upload.seek(0, os.SEEK_END)
    size = upload.tell()
    upload.seek(0)

    if size > MAX_UPLOAD_BYTES:
        return error_response('Fichier trop lourd (max 20 Mo)'), None

    return None, upload


# ---------------------------------------------------------------------------
# Temp-file context manager
# ---------------------------------------------------------------------------

@contextmanager
def temp_pdf(upload):
    """Save *upload* to a temporary file, yield its path, then clean up."""
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
    try:
        upload.save(tmp.name)
        tmp.close()
        yield tmp.name
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Colour detection
# ---------------------------------------------------------------------------

CHANNEL_THRESHOLD = 15
COLOUR_RATIO_THRESHOLD = 0.02
RENDER_SCALE = 0.3


def is_pixel_chromatic(r, g, b, threshold=CHANNEL_THRESHOLD):
    """True when any pair of RGB channels differs by more than *threshold*."""
    return (abs(r - g) > threshold
            or abs(r - b) > threshold
            or abs(g - b) > threshold)


def count_color_pages(doc):
    """Return the number of pages in *doc* that contain significant colour."""
    count = 0
    for page in doc:
        if _is_page_color(page):
            count += 1
    return count


def _is_page_color(page):
    pix = page.get_pixmap(matrix=fitz.Matrix(RENDER_SCALE, RENDER_SCALE))
    samples = pix.samples
    total_pixels = pix.width * pix.height
    color_pixels = 0
    for i in range(0, len(samples), 3):
        if is_pixel_chromatic(samples[i], samples[i + 1], samples[i + 2]):
            color_pixels += 1
    ratio = color_pixels / total_pixels if total_pixels > 0 else 0
    return ratio > COLOUR_RATIO_THRESHOLD
