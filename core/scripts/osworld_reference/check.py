"""Opt-in Chromium proof for the static reference panel, not OSWorld acceptance."""
from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", type=Path, required=True)
    parser.add_argument("--screenshots", type=Path, required=True,
                        help="New directory for reference-panel-only screenshots")
    args = parser.parse_args()
    args.screenshots.mkdir(mode=0o700, exist_ok=False)
    panel = Path(__file__).with_name("panel.html").resolve(strict=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(args.chromium.resolve(strict=True)))
        try:
            context = browser.new_context(offline=True, viewport={"width": 900, "height": 650})
            page = context.new_page()
            requests = []
            page.on("request", lambda request: requests.append(request.url))
            page.goto(panel.as_uri())
            target = page.get_by_role("region", name="Örnek panel")
            review = page.get_by_role("button", name="Genişletmeyi incele")
            approve = page.get_by_role("button", name="Onayla ve paneli genişlet")
            expect(approve).to_be_disabled()
            expect(target).to_have_attribute("data-layout", "normal")
            before = target.bounding_box()["width"]
            page.screenshot(path=args.screenshots / "before.png")
            review.click()
            approve.dispatch_event("click")  # Programmatic DOM event has no authority.
            expect(target).to_have_attribute("data-layout", "normal")
            page.get_by_role("button", name="Vazgeç").click()
            expect(approve).to_be_disabled()
            expect(target).to_have_attribute("data-layout", "normal")
            review.click()
            approve.click()
            expect(target).to_have_attribute("data-layout", "genis")
            expect(approve).to_be_disabled()
            expect(review).to_be_disabled()
            assert target.bounding_box()["width"] > before
            expect(page.locator("#evidence")).to_have_text("Önce: normal. Sonra: genis.")
            page.screenshot(path=args.screenshots / "after.png")
            assert requests == [panel.as_uri()], requests
        finally:
            browser.close()
    print("PASS: fixed panel expanded only after confirmation, with two viewport images and no network.")


if __name__ == "__main__":
    main()
