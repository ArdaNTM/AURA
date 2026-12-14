"""Verify one fixed offline form workflow in an isolated Chromium context."""
import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", type=Path, required=True)
    parser.add_argument("--screenshots", type=Path, required=True)
    args = parser.parse_args()
    args.screenshots.mkdir(mode=0o700, exist_ok=False)
    url = Path(__file__).with_name("form.html").resolve(strict=True).as_uri()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(args.chromium.resolve(strict=True)))
        try:
            page = browser.new_page(offline=True, viewport={"width": 840, "height": 650})
            requests = []
            page.on("request", lambda request: requests.append(request.url))
            page.goto(url)
            title = page.get_by_label("Başlık")
            category = page.get_by_label("Kategori")
            proposed = page.get_by_role("button", name="Doldurmayı incele")
            apply = page.get_by_role("button", name="Onayla ve taslağı doldur")
            expect(apply).to_be_disabled()
            proposed.press("Enter")
            expect(page.locator("#review")).to_contain_text("Boş → Kütüphane kitabını iade et")
            expect(title).to_have_value("")
            expect(category).to_have_value("")
            page.screenshot(path=args.screenshots / "before.png")
            apply.dispatch_event("click")
            expect(title).to_have_value("")
            page.keyboard.press("Escape")
            expect(apply).to_be_disabled()
            expect(title).to_have_value("")
            proposed.press("Enter")
            title.fill("Kullanıcının düzenlemesi")
            expect(apply).to_be_disabled()
            proposed.press("Enter")
            expect(apply).to_be_disabled()
            expect(title).to_have_value("Kullanıcının düzenlemesi")
            title.fill("")
            proposed.press("Enter")
            apply.press("Enter")
            expect(title).to_have_value("Kütüphane kitabını iade et")
            expect(category).to_have_value("kisisel")
            expect(page.get_by_label("Tamamlandı")).not_to_be_checked()
            expect(apply).to_be_disabled()
            expect(proposed).to_be_disabled()
            page.screenshot(path=args.screenshots / "after.png")
            assert requests == [url], requests
        finally:
            browser.close()
    print("PASS: fixed offline form, keyboard review/commit, no overwrite or network.")


if __name__ == "__main__":
    main()
