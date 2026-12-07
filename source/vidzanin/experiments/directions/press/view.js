import {browse, collectionName, el, format, image, link, number, recordButton, start} from "../catalog.js";

function editionCaption(record) {
  const date = record.year ? " / " + record.year : "";
  return el("span", "edition-caption", collectionName(record.collection) + date);
}

function home(info) {
  const edition = info.featured.find(({cover}) => cover === "gord");
  if (edition) {
    const scan = image(edition, "", "Первая полоса «Красной Печоры»");
    const search = link("Найти выпуски", browse({q: "Гӧрд Печӧра", collection: "press"}), "series-link");
    const figure = el("figure", "front-scan", scan);
    document.querySelector("#feature").append(
      el("div", "feature-copy", editionCaption(edition),
        el("h2", "", recordButton(edition)),
        search),
      figure,
    );
  }
  const pressCollections = info.collections.filter(({key}) => ["press", "books", "history"].includes(key));
  document.querySelector("#press-collections").replaceChildren(...pressCollections.map(({key, count}) => {
    const entry = link(collectionName(key), browse({collection: key}), "section-link");
    entry.append(el("span", "", number(count)));
    return entry;
  }));
  const books = info.featured.filter(({cover}) => ["moid", "parma", "kyvbur"].includes(cover));
  document.querySelector("#press-editions").replaceChildren(...books.map((book) =>
    el("div", "edition", image(book), el("div", "", recordButton(book), editionCaption(book))),
  ));
}

function results({results: records}, root) {
  const [first, ...rest] = records;
  const scan = image(first, "", "Архивное изображение");
  if (scan) {
    root.append(el("article", "result-feature",
      el("div", "", editionCaption(first), el("h3", "", recordButton(first))),
      scan,
    ));
  }
  const list = el("ol", "columns");
  for (const record of scan ? rest : records) {
    list.append(el("li", "press-record",
      editionCaption(record), recordButton(record), el("span", "file-size", [format(record.format), record.size_display].filter(Boolean).join(" / ")),
    ));
  }
  root.append(list);
}

start({home, results});
