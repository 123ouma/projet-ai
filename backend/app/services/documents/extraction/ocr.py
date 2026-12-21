import shutil
import subprocess

OCR_DPI = 250
OCR_LANGUAGES = "fra+eng"


def ocr_available():
    return shutil.which("tesseract") is not None


def extract_page_ocr(page):

    if not ocr_available():
        raise RuntimeError("OCR_UNAVAILABLE")

    pix = page.get_pixmap(dpi=OCR_DPI, alpha=False)

    result = subprocess.run(
        [
            "tesseract", "stdin", "stdout",
            "-l", OCR_LANGUAGES,
            "--psm", "3"
        ],
        input=pix.tobytes("png"),
        capture_output=True,
        check=True,
        timeout=120
    )

    return result.stdout.decode("utf-8").strip()
