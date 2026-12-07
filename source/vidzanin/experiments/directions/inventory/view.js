import {browse, collectionName, el, folderLabel, format, getRecord, image, link, metadata, number, recordButton, sourceLinks, start, title} from "../catalog.js";

function makeTable(records, inline) {
  const heading = el("tr", "", ...["Название файла или издания", "Коллекция", "Формат", "Размер"].map((label) => {
    return Object.assign(el("th", "", label), {scope: "col"});
  }));
  const inspector = el("aside", "inspector");
  inspector.setAttribute("aria-label", "Выбранная запись");
  const media = matchMedia("(min-width: 1160px)");
  let selected = null;
  let request;

  async function show(record, control) {
    request?.abort();
    const {signal} = request = new AbortController();
    selected?.removeAttribute("aria-current");
    selected = control;
    control?.setAttribute("aria-current", "true");
    inspector.replaceChildren(el("h3", "", title(record)), el("p", "muted", "Загружаем запись…"));
    try {
      const item = await getRecord(record.id, signal);
      if (signal.aborted) return;
      const preview = image(item, "inspect-image");
      const details = recordButton(item, "full-record", "Открыть карточку");
      inspector.replaceChildren(
        el("h3", "", title(item)),
        ...[preview, metadata(item), sourceLinks(item), details].filter(Boolean),
      );
    } catch {
      if (!signal.aborted) inspector.append(el("p", "muted", "Не удалось загрузить запись."));
    }
  }

  const rows = records.map((record) => {
    const control = recordButton(record, "row-title");
    if (inline) control.addEventListener("click", (event) => {
      if (!media.matches) return;
      event.stopPropagation();
      show(record, control);
    });
    const folder = el("small", "row-path", folderLabel(record.section));
    return el("tr", "",
      el("td", "", control, folder),
      el("td", "", collectionName(record.collection)),
      el("td", "numeric", format(record.format)),
      el("td", "numeric", record.size_display || "—"),
    );
  });
  const table = el("table", "register-table", el("thead", "", heading), el("tbody", "", ...rows));
  if (!inline) return table;
  if (media.matches) show(records[0], rows[0].querySelector("button"));
  else inspector.append(el("p", "muted", "Выбери запись, чтобы посмотреть её данные."));
  return el("div", "register", table, inspector);
}

function home(info) {
  const collections = document.querySelector("#ledger-collections");
  collections.append(el("h2", "", "Коллекции"));
  for (const {key, count} of info.collections) {
    const entry = link(collectionName(key), browse({collection: key}));
    entry.append(el("span", "numeric", number(count)));
    collections.append(entry);
  }
  const target = document.querySelector("#ledger-examples");
  if (info.featured.length) target.append(makeTable(info.featured, false));
  const sample = info.featured.find(({cover}) => cover === "moid");
  if (sample) {
    target.append(el("div", "source-sample",
      image(sample),
      el("div", "", el("h3", "", "Из каталожной записи к скану"),
        el("p", "", "Оригинальное имя файла, путь и ссылки на источник доступны в карточке."),
        recordButton(sample, "full-record"),
      ),
    ));
  }
}

start({home, results: ({results}, root) => root.append(makeTable(results, true))});
