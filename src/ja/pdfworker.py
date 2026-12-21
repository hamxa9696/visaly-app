"""Print one HTML file to PDF in its own process, so a stuck browser can be killed safely.

Usage: python -m ja.pdfworker INPUT.html OUTPUT.pdf [EXECUTABLE]
"""

import sys
from pathlib import Path


def main(argv):
    source, output = Path(argv[0]), Path(argv[1])
    executable = argv[2] if len(argv) > 2 and argv[2] else None
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=executable, chromium_sandbox=True, timeout=45_000
        )
        try:
            page = browser.new_page(offline=True)
            page.set_content(source.read_text("utf-8"), timeout=15_000)
            page.pdf(path=output, prefer_css_page_size=True, display_header_footer=False)
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as error:  # noqa: BLE001 - reported to the parent through stderr
        print(str(error).splitlines()[0] if str(error) else type(error).__name__, file=sys.stderr)
        sys.exit(1)
