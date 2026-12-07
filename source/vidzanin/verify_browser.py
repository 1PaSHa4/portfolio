import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parent
server = subprocess.Popen(
    [sys.executable, "-B", "serve.py", "--port", "0"],
    cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
)

try:
    url = server.stdout.readline().strip().split(" ", 1)[1]
    with urlopen(url + "api/info", timeout=5) as response:
        info = json.load(response)
    assert (info["count"], info["listed"], info["directories"]) == (188110, 3257, 3259)
    assert len(info["featured"]) == 7
    with sync_playwright() as pw:
        edge = Path(os.environ["ProgramFiles(x86)"], "Microsoft/Edge/Application/msedge.exe")
        browser = pw.chromium.launch(executable_path=edge, headless=True)
        desktop = browser.new_page(viewport={"width": 1440, "height": 1200}, color_scheme="light")
        errors, external = [], []
        desktop.on("pageerror", lambda error: errors.append(str(error)))
        desktop.on("request", lambda request: external.append(request.url) if not request.url.startswith(url) else None)
        desktop.goto(url)
        expect(desktop.locator(".hero h1")).to_have_text("Цифровой архив коми культуры")
        expect(desktop.locator(".collection")).to_have_count(6)
        expect(desktop.locator(".stack-cover img")).to_have_count(3)
        for image in desktop.locator(".stack-cover img").all():
            assert image.evaluate("(img) => img.complete && img.naturalWidth > 0")
        for preview in desktop.locator(".preview:has(img)").all():
            assert preview.evaluate("(box) => box.querySelector('img').getBoundingClientRect().bottom <= box.getBoundingClientRect().bottom")
        desktop.screenshot(path=root / "Видзанін — главная.png")
        for query in ["Кывбуръяс", "Kyvburyas", "Kyvbur'jas", "КЫВБУРЪЯС"]:
            response = desktop.request.get(url + "api/items?q=" + quote(query)).json()
            assert response["total"] == 11, (query, response["total"])
            assert response["results"][0]["verified_title"] == "Кывбуръяс"
        for query in ["Парма-юргӧм", "Parma-yurgom", "парма юргӧм", "Парма-юргӧм"]:
            response = desktop.request.get(url + "api/items?q=" + quote(query)).json()
            assert response["results"][0]["verified_title"] == "Парма-юргӧм", query
        expect(desktop.locator('input[name="q"]')).to_be_visible()
        desktop.locator('input[name="q"]').fill("Гӧрд Печӧра")
        desktop.locator('input[name="q"]').press("Enter")
        expect(desktop.locator("#results h3").first).to_have_text("Красная Печора. № 4")
        desktop.locator('select[name="collection"]').select_option("press")
        expect(desktop.locator("#results h3").first).to_have_text("Красная Печора. № 4")
        desktop.locator('select[name="format"]').select_option("pdf")
        expect(desktop.locator("#results h3").first).to_have_text("Красная Печора. № 4")
        desktop.locator('select[name="section"]').select_option("pdf_kom")
        expect(desktop.locator("#results h3").first).to_have_text("Красная Печора. № 4")
        expected_hash = desktop.evaluate("location.hash")
        desktop.get_by_role("button", name="Список").click()
        expect(desktop.locator(".row-link").first).to_contain_text("Красная Печора")
        desktop.locator(".row-link").first.click()
        expect(desktop.locator("main h1")).to_have_text("Красная Печора. № 4")
        expect(desktop.get_by_role("link", name="Открыть файл")).to_have_attribute("href", info["featured"][5]["url"])
        expect(desktop.get_by_role("link", name="Открыть папку")).to_have_attribute("href", info["featured"][5]["listing_url"])
        desktop.get_by_role("link", name="Назад в каталог").click()
        expect(desktop.locator(".row-link").first).to_contain_text("Красная Печора")
        assert desktop.evaluate("location.hash") == expected_hash
        desktop.get_by_role("link", name="Далее").click()
        expect(desktop.locator(".pagination span")).to_contain_text("Страница 2")
        desktop.get_by_role("link", name="Сбросить").click()
        expect(desktop.locator(".result-bar")).to_contain_text("188")
        # A pasted citation can contain details absent from the file record.
        search_input = desktop.locator('input[name="q"]')
        search_input.fill("«Кывбуръяс». 1938. С. 5")
        search_input.press("Enter")
        expect(desktop.locator(".state")).to_contain_text("по названию из ссылки «Кывбуръяс»")
        expect(desktop.locator(".row-link").first).to_contain_text("Кывбуръяс")
        citation = "«Они любили край родной». Сыктывкар, 1993. Глава 6 — «Дмитрий Батиев, известный и неизвестный»"
        search_input.fill(citation)
        search_input.press("Enter")
        expect(desktop.locator(".state")).to_contain_text("Проверили и название из ссылки «Они любили край родной»")
        expect(desktop.locator(".result-bar")).to_contain_text("Найдено 0")
        expect(search_input).to_have_value(citation)
        search_input.fill("«Они любили край родной»")
        search_input.press("Enter")
        expect(desktop.locator(".state")).to_contain_text("Индекс охватывает имена файлов")
        expect(desktop.locator(".state")).not_to_contain_text("Проверили и название")
        search_input.fill("Дмитрий Батиев")
        search_input.press("Enter")
        expect(desktop.locator(".row-link").first).to_contain_text("Дмитрий Александрович Батиев")
        expect(desktop.locator(".row-link").first).to_contain_text("И. Л. Жеребцов · 2016")
        desktop.locator('input[name="q"]').fill("zzzzzzz-no-record-2d955a")
        desktop.locator('input[name="q"]').press("Enter")
        expect(desktop.locator(".state")).to_contain_text("Совпадений нет")
        expect(desktop.locator('#language')).to_have_value("ru")
        desktop.locator('#language').select_option("en")
        expect(desktop.locator("main h1")).to_have_text("Catalogue")
        expect(desktop.locator(".state")).to_contain_text("No matches")
        desktop.locator('#language').select_option("kpv")
        expect(desktop.get_by_role("button", name="Корсьны")).to_be_visible()
        assert not errors, errors
        assert not external, external

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True,
                                  device_scale_factor=1, has_touch=True, color_scheme="light")
        mobile.goto(url)
        expect(mobile.locator(".hero h1")).to_be_visible()
        mobile.get_by_role("button", name="Тёмная тема").click()
        expect(mobile.locator("html")).to_have_attribute("data-theme", "dark")
        mobile.reload()
        expect(mobile.locator("html")).to_have_attribute("data-theme", "dark")
        expect(mobile.locator(".hero h1")).to_be_visible()
        mobile.locator(".stack-cover img").evaluate_all("(images) => Promise.all(images.map(img => img.decode()))")
        mobile.screenshot(path=root / "Видзанін — мобильная версия.png")
        for page in [url, url + "#catalog", url + "#collections", url + "#about",
                     url + "#item/" + info["featured"][0]["id"]]:
            mobile.goto(page)
            expect(mobile.locator("h1")).to_be_visible()
            assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth"), page

        if "--live-previews" in sys.argv:
            assert info["auto_preview"]
            catalogue = url + "#catalog?q=" + quote("кывбур") + "&collection=books"
            page = browser.new_page()
            generated = []
            page.on("request", lambda request: generated.append(request.url) if request.method == "POST" else None)
            page.goto(catalogue)
            for entry in ("Кывбур_чукор_1932", "кывбуръяс_1969"):
                card = page.locator(".file-card").filter(has_text=entry)
                expect(card).to_be_visible()
                was_cached = bool(card.locator("img").count())
                previous_requests = len(generated)
                card.locator("a").click()
                preview = page.locator(".detail-cover img")
                expect(preview).to_have_attribute("src", re.compile(r"^/previews/"), timeout=25_000)
                preview.evaluate("(image) => image.decode()")
                assert len(generated) == previous_requests + int(not was_cached)
                page.get_by_role("link", name="Назад в каталог").click()
                expect(card.locator("img")).to_be_visible()
                cached_requests = len(generated)
                card.locator("a").click()
                expect(preview).to_be_visible()
                assert len(generated) == cached_requests
                page.get_by_role("link", name="Назад в каталог").click()
            print("OK: generated previews in the cards and catalogue, cache reused")
        browser.close()
    print("OK: archive counts, scans, Cyrillic and Latin, filters, list, pagination, record links, back, empty state, three locales, dark mode and mobile layout")
finally:
    server.terminate()
    server.wait(timeout=10)
