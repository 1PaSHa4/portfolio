"""Render the first page of a small, explicitly selected set of archive PDFs."""
import argparse
import csv
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler

ROOT = Path(__file__).resolve().parent
LIMIT = 2_800_000
SELECTION = {
    "parma": "/pdf_kom/Collections_kom/kpv_Парма_юргӧм_1926.pdf",
    "kyvbur": "/pdf_kom/Collections_kom/kpv_Кывбуръяс_1938.pdf",
    "moid": "/pdf_kom/Folklore_kom/kpv_Мойдан кывъяс_1922.pdf",
    "gord": "/pdf_kom/Newspapers_kom/kom_gord_pecora_1920-1938/kpv_Gord_Pecora_1920/kpv_Gord_Pecora_1920_10_20_04.pdf",
    "traktor": "/pdf_kom/Agricultura_kom/kpv_1931_Савченко_тракторъяс.pdf",
    "illia": "/pdf_kom/Komi_writers_kom/kpv_Илля Вась_1962_ЗбК.pdf",
    "pyd": "/pdf_kom/Komi_writers_kom/kpv_Педь Гень_1962_ыот.pdf",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    wanted = {unicodedata.normalize("NFC", path): key for key, path in SELECTION.items()}
    urls = {}
    with args.csv.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = wanted.get(unicodedata.normalize("NFC", row["path"]))
            if key:
                urls[key] = row["url"]
    if urls.keys() != SELECTION.keys():
        parser.error(f"Missing selected PDFs: {sorted(SELECTION.keys() - urls.keys())}")
    output = ROOT / "public" / "covers"
    output.mkdir(exist_ok=True)
    opener = build_opener(NoRedirect())
    with tempfile.TemporaryDirectory() as temporary:
        pdf = Path(temporary) / "scan.pdf"
        for key in SELECTION:
            if (output / f"{key}.jpg").exists():
                continue
            url = urls[key]
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or parsed.netloc != "vidzanin.komikyv.com":
                raise ValueError(url)
            with opener.open(url, timeout=18) as response:
                if int(response.headers.get("Content-Length", 0)) > LIMIT:
                    raise ValueError(f"{key} exceeds the transfer limit")
                data = response.read(LIMIT + 1)
            if len(data) > LIMIT or not data.startswith(b"%PDF-"):
                raise ValueError(f"{key}: invalid or oversized PDF")
            pdf.write_bytes(data)
            subprocess.run(
                ["pdftoppm", "-f", "1", "-l", "1", "-singlefile", "-scale-to", "640",
                 "-jpeg", "-jpegopt", "quality=85", str(pdf), str(output / key)],
                check=True,
            )
            print(f"{key}: {len(data):,} bytes", flush=True)
            time.sleep(0.7)


if __name__ == "__main__":
    main()
