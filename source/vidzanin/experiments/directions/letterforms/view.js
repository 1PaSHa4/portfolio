import {browse, collectionName, el, format, image, link, recordButton, start} from "../catalog.js";

function home(info) {
  const items = info.featured.filter(({cover}) => ["kyvbur", "parma", "moid"].includes(cover));
  const specimens = items.map((record) => {
    const control = recordButton(record, "specimen-name");
    control.lang = "kv";
    return el("figure", "specimen", image(record),
      el("figcaption", "", control, el("span", "", String(record.year))),
    );
  });
  document.querySelector("#specimens").append(...specimens);
}

function results({results: records}, root, {params}) {
  const paired = new Map([
    ["кывбуръяс", "Kyvburyas"], ["kyvburyas", "Кывбуръяс"],
    ["парма-юргӧм", "Parma-yurgom"], ["parma-yurgom", "Парма-юргӧм"],
  ]);
  const alternate = paired.get(params.get("q")?.toLowerCase());
  if (alternate) {
    const other = link(alternate, browse({...Object.fromEntries(params), q: alternate, page: null}));
    root.append(el("p", "try-other", "Проверить другое написание ", other));
  }
  root.append(el("div", "pair-head", el("span", "", "Сверенное название"), el("span", "", "Имя файла в архиве")));
  const table = el("ol", "paired-records");
  for (const record of records) {
    const scan = image(record, "pair-cover");
    const end = el("div", "file-spelling", recordButton(record, "file-name", record.title),
      el("p", "pair-meta", [collectionName(record.collection), format(record.format)].join(" / ")),
    );
    const entry = el("div", "type-spelling");
    if (scan) entry.append(scan);
    entry.append(record.verified_title ? recordButton(record, "verified-name") : el("span", "muted", "—"));
    table.append(el("li", "spelling-row", entry, end));
  }
  root.append(table);
}

start({home, results});
