"""Verify the five directions in Playwright and capture their comparison images."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent
SAMPLES = {
    "press": ("Гӧрд Печӧра", "Красная Печора. № 4"),
    "light-table": ("Кывбуръяс", "Кывбуръяс"),
    "inventory": ("Гӧрд Печӧра", "Красная Печора. № 4"),
    "letterforms": ("Kyvburyas", "Кывбуръяс"),
    "folders": ("Печӧра", "Красная Печора. № 4"),
}
DEVICES = {"desktop": (1440, 1000), "mobile": (390, 844)}


def fits(page, width):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (page.url, width)


def capture(page, name, device, width, record=None):
    expect(page.locator("body")).to_have_attribute("data-screen", "search" if record else "home")
    if record:
        expect(page.locator("#matches")).to_contain_text(record)
        expect(page.locator("#matches")).to_have_attribute("aria-busy", "false")
        if name == "inventory" and width >= 1160:
            expect(page.locator(".inspector").get_by_role("link", name="Открыть файл")).to_be_visible()
    page.evaluate("document.fonts.ready")
    page.locator("img").evaluate_all("(images) => Promise.all(images.map(img => img.decode()))")
    fits(page, width)
    state = "search" if record else "home"
    page.screenshot(path=ROOT / "screenshots" / f"{name}-{state}-{device}.jpg",
                    type="jpeg", quality=89, animations="disabled")


def verify_direction(browser, base, name, sample, device, size):
    width, height = size
    mobile = device == "mobile"
    page = browser.new_page(viewport={"width": width, "height": height},
                            is_mobile=mobile, has_touch=mobile, reduced_motion="reduce")
    page.set_default_timeout(10000)
    issues = []
    page.on("pageerror", lambda error: issues.append(str(error)))
    page.on("response", lambda response: issues.append(f"{response.status} {response.url}")
            if response.status >= 400 else None)
    page.on("request", lambda request: issues.append(f"{request.method} {request.url}")
            if request.method != "GET" or not request.url.startswith(base) else None)
    route = base + "experiments/directions/" + name + "/"
    page.goto(route)
    capture(page, name, device, width)

    if name == "light-table":
        original = page.locator(".artifact").get_attribute("src")
        page.locator(".strip button").nth(1).click()
        expect(page.locator(".artifact")).not_to_have_attribute("src", original)
        page.get_by_role("button", name="Увеличить изображение").click()
        expect(page.locator(".scan-frame")).to_have_class(re.compile("enlarged"))
        page.get_by_role("button", name="Уменьшить изображение").click()
    if name == "folders":
        page.locator('#folder-map a[href="?find=1&section=pdf_kom"]').click()
        expect(page.locator("#result-heading")).to_have_text("/pdf_kom/")
        expect(page.locator("#filter-section")).to_have_value("pdf_kom")
        expect(page.locator(".folder-group")).to_have_count(1)
        page.goto(route)

    query, record = sample
    box = page.get_by_role("searchbox")
    box.fill(query)
    box.press("Enter")
    box.blur()
    capture(page, name, device, width, record)
    with urlopen(base + "api/items?" + urlencode({"q": query}), timeout=5) as response:
        expected = json.load(response)["total"]
    actual = int(re.sub(r"\D", "", page.locator("#status").inner_text()))
    assert expected == actual
    first = page.locator("#matches button[data-record]").first
    if name == "inventory" and not mobile:
        second = page.locator("#matches .register-table tbody button").nth(1)
        second.click()
        expect(page.locator(".inspector h3")).to_have_text(second.inner_text())
        expect(page.locator(".inspector").get_by_role("link", name="Открыть файл")).to_be_visible()
        first = page.locator(".inspector button")
    if name == "light-table":
        page.locator(".result-choices button").nth(1).click()
        expect(page.locator(".result-choices button").nth(1)).to_have_attribute("aria-pressed", "true")
        page.locator(".result-choices button").first.click()
    first.scroll_into_view_if_needed()
    scroll_before = page.evaluate("window.scrollY")
    first.click()
    details = page.locator("#file-record") if mobile else page.get_by_role("dialog")
    expect(details.get_by_role("link", name="Открыть файл")).to_have_attribute("href", re.compile(r"^https?://vidzanin\.komikyv\.com/"))
    expect(details.get_by_role("link", name="Открыть папку")).to_be_visible()
    fits(page, width)
    if mobile:
        expect(page).to_have_url(re.compile(r"[?&]item=[a-f0-9]{20}"))
        details.get_by_role("link", name="Назад к выдаче").click()
    else:
        page.keyboard.press("Escape")
    expect(details).to_be_hidden()
    expect(first).to_be_focused()
    if mobile:
        assert abs(page.evaluate("window.scrollY") - scroll_before) <= 1

    if page.get_by_role("link", name="Далее", exact=True).count():
        page.get_by_role("link", name="Далее", exact=True).click()
        expect(page.locator("#pager")).to_contain_text("2 из")
        page.go_back()
        expect(page.locator("#pager")).to_contain_text("1 из")
    if name == "letterforms":
        page.locator(".try-other").get_by_role("link", name="Кывбуръяс").click()
        expect(box).to_have_value("Кывбуръяс")
        expect(page.locator("#matches")).to_contain_text("Кывбуръяс")
        assert actual == int(re.sub(r"\D", "", page.locator("#status").inner_text()))

    filters = page.locator("#filters select")
    selected = filters.first.locator("option").nth(1).get_attribute("value")
    filters.first.select_option(selected)
    expect(page.locator("#matches")).to_have_attribute("aria-busy", "false")
    assert filters.first.input_value() == selected
    page.get_by_role("link", name=re.compile(r"Очистить фильтры|Сбросить")).click()
    expect(box).to_have_value("")
    box.fill("zz-vidzanin-no-match-908765")
    box.press("Enter")
    expect(page.locator("#status")).to_have_text("Найдено 0")
    expect(page.locator(".empty")).to_be_visible()
    assert not issues, issues
    page.close()
    print(f"PASS {name} {device}, {actual:,} matches")


def verify_overview(browser, base):
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.goto(base + "experiments/")
    expect(page.get_by_role("heading", level=1)).to_have_text("Пять способов открыть архив")
    expect(page.locator(".overview a")).to_have_count(len(SAMPLES))
    for name in SAMPLES:
        card = page.locator("article#" + name)
        card.locator("summary").click()
        expect(card.get_by_role("link", name="Открыть прототип")).to_be_visible()
        for screenshot in card.locator(".screens img").all():
            path = screenshot.get_attribute("src")
            response = page.request.get(base + "experiments/" + path)
            assert response.ok and response.headers["content-type"] == "image/jpeg", path
        url = card.get_by_role("link", name="Общий запрос").get_attribute("href")
        probe = browser.new_page()
        probe.goto(base + "experiments/" + url)
        expect(probe.locator("#status")).to_have_text(re.compile(r"Найдено 1\s070"))
        probe.close()
    fits(page, 1440)
    page.set_viewport_size({"width": 390, "height": 844})
    fits(page, 390)
    page.get_by_role("link", name=re.compile("Раннее сравнение")).click()
    expect(page.locator("#status")).to_have_text(re.compile(r"Найдено 188\s110"))
    page.goto(base)
    expect(page.locator(".hero h1")).to_have_text("Цифровой архив коми культуры")
    page.close()
    print("PASS comparison page, 20 image URLs, shared query, early comparison and original homepage")


def verify_short_mobile_record(browser, base):
    page = browser.new_page(viewport={"width": 390, "height": 350}, is_mobile=True, has_touch=True)
    for direction, query, collection, title in (
        ("press", "Кывбур", "books", "Кывбуръяс"),
        ("light-table", "Кывбуръяс", "", "kpv_Ленин"),
    ):
        address = base + "experiments/directions/" + direction + "/?" + urlencode(
            {"q": query, "collection": collection}
        )
        page.goto(address)
        matches = page.locator("#matches")
        if direction == "light-table":
            selected = matches.locator(".result-choices button").filter(has_text=title)
            selected.click()
            opened = matches.get_by_role("button", name="Карточка и ссылки")
        else:
            opened = matches.get_by_role("button", name=title, exact=True)
        opened.scroll_into_view_if_needed()
        scroll_before = page.evaluate("window.scrollY")
        opened.click()
        details = page.locator("#file-record")
        expect(details.get_by_role("heading")).to_contain_text(title)
        expect(details.get_by_role("link", name="Открыть файл")).to_be_in_viewport()
        assert details.bounding_box()["height"] > 350
        path = details.get_by_text("Путь", exact=True)
        path.scroll_into_view_if_needed()
        expect(path).to_be_in_viewport()
        page.go_back()
        expect(opened).to_be_focused()
        assert abs(page.evaluate("window.scrollY") - scroll_before) <= 1
        if direction == "light-table":
            expect(selected).to_have_attribute("aria-pressed", "true")
        expect(page.get_by_role("searchbox")).to_have_value(query)
        page.go_forward()
        expect(details.get_by_role("heading")).to_contain_text(title)
        details_address = page.url
        page.goto(details_address)
        expect(details.get_by_role("link", name="Открыть файл")).to_be_visible()
        details.get_by_role("link", name="Назад к выдаче").click()
        expect(page.get_by_role("searchbox")).to_have_value(query)
        expect(details).to_be_hidden()
    page.close()
    print("PASS short mobile preview, both reported records, history and return to selection")


def main():
    (ROOT / "screenshots").mkdir(exist_ok=True)
    server = subprocess.Popen([sys.executable, "-B", str(ROOT / "run.py"), "--port", "0"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        base = server.stdout.readline().strip().split(" ", 2)[2].removesuffix("experiments/")
        with sync_playwright() as pw:
            edge = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"),
                        "Microsoft/Edge/Application/msedge.exe")
            browser = pw.chromium.launch(executable_path=edge if edge.is_file() else None)
            for name, sample in SAMPLES.items():
                for device, size in DEVICES.items():
                    verify_direction(browser, base, name, sample, device, size)
                page = browser.new_page()
                for width in (320, 768, 1024):
                    page.set_viewport_size({"width": width, "height": 900})
                    route = base + "experiments/directions/" + name + "/"
                    for screen, address in (("home", route), ("search", route + "?" + urlencode({"q": sample[0]}))):
                        page.goto(address)
                        expect(page.locator("body")).to_have_attribute("data-screen", screen)
                        if screen == "search":
                            expect(page.locator("#matches")).to_have_attribute("aria-busy", "false")
                        fits(page, width)
                page.close()
            verify_overview(browser, base)
            verify_short_mobile_record(browser, base)
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=5)


if __name__ == "__main__":
    main()
