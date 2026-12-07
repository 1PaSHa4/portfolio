import {browse, button, collectionName, el, format, image, link, recordButton, start, title} from "../catalog.js";

function arrange(records, root, inResults = false) {
  const frame = el("div", "scan-frame");
  frame.setAttribute("role", "region");
  frame.setAttribute("aria-label", "Поле просмотра");
  const text = el("div", "scan-label");
  const chooser = el("div", inResults ? "result-choices" : "strip");
  const items = [];
  const scanButton = button("Увеличить изображение", () => {
    const enlarged = frame.classList.toggle("enlarged");
    frame.tabIndex = enlarged ? 0 : -1;
    scanButton.setAttribute("aria-pressed", String(enlarged));
    scanButton.textContent = enlarged ? "Уменьшить изображение" : "Увеличить изображение";
    if (!enlarged) frame.scrollTo(0, 0);
  }, "zoom");

  function show(index) {
    const record = records[index];
    const preview = image(record, "artifact", "Изображение из архива");
    scanButton.hidden = !preview;
    scanButton.setAttribute("aria-pressed", "false");
    scanButton.textContent = "Увеличить изображение";
    frame.classList.remove("enlarged");
    frame.tabIndex = -1;
    frame.replaceChildren(preview || el("div", "no-preview", "Для этого файла нет локального изображения"));
    frame.scrollTo(0, 0);
    const label = el("h3", "", title(record));
    if (record.verified_title && ["pyd", "illia", "kyvbur", "moid", "parma", "traktor"].includes(record.cover)) label.lang = "kv";
    text.replaceChildren(
      el("p", "artifact-kind", collectionName(record.collection)),
      label,
      el("p", "artifact-credit", [record.credit, record.year].filter(Boolean).join(", ")),
      el("p", "file-format", [format(record.format), record.size_display].filter(Boolean).join(" / ")),
      scanButton,
      recordButton(record, "open-record", "Карточка и ссылки"),
    );
    for (const [position, item] of items.entries()) item.setAttribute("aria-pressed", String(position === index));
  }

  records.forEach((record, index) => {
    const choice = button(el("span", "choice-name", title(record)), () => show(index), "artifact-choice");
    const thumbnail = image(record, "thumb");
    if (thumbnail) choice.prepend(thumbnail);
    else if (!inResults) choice.prepend(el("span", "thumb-text", format(record.format)));
    items.push(choice);
    chooser.append(choice);
  });
  const stage = el("div", "stage", frame, text);
  root.append(inResults ? el("div", "search-table", chooser, stage) : el("div", "", stage, chooser));
  show(0);
}

function home(info) {
  const editions = [...info.featured];
  const chosen = editions.findIndex(({cover}) => cover === "pyd");
  if (chosen > 0) editions.unshift(...editions.splice(chosen, 1));
  if (editions.length) arrange(editions, document.querySelector("#table"));
  const all = link("Открыть каталог", browse(), "open-table-catalog");
  document.querySelector("#table").append(all);
}

start({home, results: ({results}, root) => arrange(results, root, true)});
