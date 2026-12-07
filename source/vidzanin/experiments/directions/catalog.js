const collectionNames = new Map([
  ["books", "Книги"], ["press", "Газеты и журналы"], ["history", "История края"],
  ["dictionaries", "Словари"], ["audio", "Аудио"], ["manuscripts", "Рукописи"],
  ["linguistics", "Языкознание"], ["images", "Изображения"], ["video", "Видео"],
  ["other", "Прочие файлы"],
]);

export const collectionName = (key) => collectionNames.get(key) || key;
export const number = new Intl.NumberFormat("ru").format;
export const title = (record) => record.verified_title || record.title;
export const format = (key) => key ? key.toUpperCase() : "—";
export const folderLabel = (key) => key === "/" ? "/" : "/" + key + "/";

export function el(tag, className = "", ...parts) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...parts);
  return element;
}

export function link(label, href, className = "") {
  return Object.assign(el("a", className, label), {href});
}

export function button(label, action, className = "") {
  const control = Object.assign(el("button", className, label), {type: "button"});
  control.addEventListener("click", action);
  return control;
}

export function browse(parameters = {}) {
  const params = new URLSearchParams({find: "1"});
  for (const [key, value] of Object.entries(parameters)) {
    if (value) params.set(key, value);
  }
  return "?" + params;
}

export function image(record, className = "", alt = "") {
  let src;
  if (/^[a-z]+$/.test(record.cover || "")) src = "/covers/" + record.cover + ".jpg";
  else if (/^\/previews\/[a-f0-9]{20}-[a-f0-9]{12}\.jpg$/.test(record.preview || "")) src = record.preview;
  if (!src) return null;
  return Object.assign(el("img", className), {src, alt, decoding: "async"});
}

export function recordButton(record, className = "", label = title(record)) {
  const control = Object.assign(el("button", className, label), {type: "button"});
  control.dataset.record = record.id;
  return control;
}

export async function getRecord(id, signal) {
  if (!/^[a-f0-9]{20}$/.test(id)) throw new Error("Missing record");
  return getJSON("/api/item/" + id, signal);
}

function sourceLink(label, address) {
  try {
    const url = new URL(address);
    if (url.host !== "vidzanin.komikyv.com" || !["http:", "https:"].includes(url.protocol)) return null;
    return Object.assign(link(label, url.href), {target: "_blank", rel: "noopener noreferrer"});
  } catch {
    return null;
  }
}

export function sourceLinks(record) {
  const links = [
    sourceLink("Открыть файл", record.url), sourceLink("Открыть папку", record.listing_url),
  ].filter(Boolean);
  return el("div", "source-links", ...links);
}

export function metadata(record) {
  const fields = el("dl", "record-facts");
  for (const [label, value] of [
    ["Имя файла", record.title], ["Автор", record.credit], ["Год", record.year],
    ["Коллекция", collectionName(record.collection)], ["Формат", record.format?.toUpperCase()],
    ["Размер", record.size_display], ["Изменён", record.modified], ["Путь", record.path],
  ]) {
    if (value) fields.append(el("dt", "", label), el("dd", "", String(value)));
  }
  return fields;
}

async function getJSON(path, signal) {
  const response = await fetch(path, {signal});
  if (!response.ok) throw new Error("HTTP " + response.status);
  return response.json();
}

function recordContent(container, heading) {
  const body = el("div", "detail-body");
  const notice = el("p", "muted");
  notice.setAttribute("role", "status");
  container.append(notice, body);
  let request;

  async function load(id) {
    request?.abort();
    const {signal} = request = new AbortController();
    heading.textContent = "Карточка файла";
    notice.hidden = false;
    notice.textContent = "Загружаем карточку…";
    body.replaceChildren();
    try {
      const record = await getRecord(id, signal);
      if (signal.aborted) return;
      heading.textContent = title(record);
      if (!record.verified_title && record.title.includes("_")) {
        const [first, ...parts] = record.title.split("_");
        heading.replaceChildren(first);
        for (const part of parts) heading.append("_", el("wbr"), part);
      }
      notice.hidden = true;
      const preview = image(record, "detail-image", "Изображение из архива");
      body.append(sourceLinks(record));
      if (preview) body.append(preview);
      body.append(metadata(record));
    } catch {
      if (!signal.aborted) notice.textContent = "Не удалось загрузить карточку.";
    }
  }
  return {load, cancel: () => request?.abort()};
}

function addDetailsDialog() {
  const dialog = el("dialog", "record-dialog");
  const heading = Object.assign(el("h2"), {id: "detail-title"});
  const close = button("Закрыть", () => dialog.close(), "detail-close");
  close.autofocus = true;
  dialog.setAttribute("aria-labelledby", heading.id);
  dialog.append(el("div", "detail-head", heading, close));
  const detail = recordContent(dialog, heading);
  document.body.append(dialog);
  dialog.addEventListener("close", detail.cancel);

  return (id) => {
    detail.load(id);
    if (!dialog.open) dialog.showModal();
  };
}

function addRecordPage(main, restoreBrowse) {
  const page = Object.assign(el("main", "record-page wrap"), {id: "file-record", hidden: true});
  const heading = Object.assign(el("h1"), {id: "file-record-title", tabIndex: -1});
  const back = link("Назад", "", "record-back");
  page.setAttribute("aria-labelledby", heading.id);
  page.append(back, heading);
  const detail = recordContent(page, heading);
  main.after(page);
  let returnPosition;
  let shownId;

  back.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (history.state?.archiveRecord) history.back();
    else {
      history.replaceState(null, "", back.href);
      restoreBrowse();
    }
  });

  return {
    remember(control) {
      returnPosition = {control, y: window.scrollY};
    },
    show(id, address, searching) {
      if (shownId === id && back.href === new URL(address, location.href).href) return;
      shownId = id;
      back.href = address;
      back.textContent = searching ? "← Назад к выдаче" : "← Назад на главную";
      main.hidden = true;
      page.hidden = false;
      detail.load(id);
      heading.focus({preventScroll: true});
      window.scrollTo(0, 0);
    },
    hide() {
      if (page.hidden) return;
      shownId = undefined;
      detail.cancel();
      page.hidden = true;
      main.hidden = false;
      if (returnPosition?.control.isConnected) {
        returnPosition.control.focus({preventScroll: true});
        window.scrollTo(0, returnPosition.y);
      }
      returnPosition = undefined;
    },
  };
}

const settings = {
  collection: ["Коллекция", "Все коллекции"],
  section: ["Папка архива", "Все папки"],
  format: ["Формат", "Все форматы"],
  sort: ["Порядок", "По совпадению"],
};

function makeFilters(info, form) {
  const root = form.querySelector("#filters");
  const options = {
    collection: info.collections.map(({key}) => [key, collectionName(key)]),
    section: info.sections.map(({key}) => [key, folderLabel(key)]),
    format: info.formats.map(({key}) => [key || "(none)", key ? format(key) : "Без расширения"]),
    sort: [["title", "По имени"], ["recent", "По изменению файла"]],
  };
  for (const key of form.dataset.filters.split(" ").filter(Boolean)) {
    const [label, any] = settings[key];
    const select = Object.assign(el("select"), {id: "filter-" + key, name: key});
    select.add(new Option(any, ""));
    for (const [value, name] of options[key]) select.add(new Option(name, value));
    root.append(el("div", "field", Object.assign(el("label", "", label), {htmlFor: select.id}), select));
  }
}

export async function start({home, results}) {
  const form = document.querySelector("#search");
  const intro = document.querySelector("#home");
  const listing = document.querySelector("#catalog");
  const matches = document.querySelector("#matches");
  const heading = document.querySelector("#result-heading");
  const status = document.querySelector("#status");
  const pager = document.querySelector("#pager");
  const main = document.querySelector("main");
  const keys = ["q", "collection", "section", "format", "sort"];
  const openDialog = addDetailsDialog();
  const recordPage = addRecordPage(main, renderLocation);
  const compact = matchMedia("(max-width: 760px), (pointer: coarse)");
  main.addEventListener("click", (event) => {
    const control = event.target.closest("button[data-record]");
    if (!control) return;
    if (!compact.matches) {
      openDialog(control.dataset.record);
      return;
    }
    recordPage.remember(control);
    const params = new URLSearchParams(location.search);
    params.set("item", control.dataset.record);
    history.pushState({archiveRecord: true}, "", "?" + params);
    renderLocation();
  });
  let info;
  let request;
  let renderedQuery;
  try {
    info = await getJSON("/api/info");
    makeFilters(info, form);
    home(info);
  } catch {
    document.querySelector("#startup").replaceChildren(
      "Локальный каталог недоступен. ",
      button("Повторить", () => location.reload()),
    );
    return;
  }
  document.querySelector("#startup").hidden = true;
  const attribution = document.querySelector("#snapshot");
  attribution.textContent = "Снимок от " + info.date.split("-").reverse().join(".");

  function renderLocation() {
    const params = new URLSearchParams(location.search);
    const record = params.get("item");
    params.delete("item");
    const query = params.toString();
    const searching = params.has("find") || keys.some((key) => params.has(key)) || params.has("page");
    if (query !== renderedQuery) {
      renderedQuery = query;
      renderBrowse(params, searching);
    }
    if (record) {
      const address = location.pathname + (query ? "?" + query : "");
      recordPage.show(record, address, searching);
    } else {
      recordPage.hide();
    }
  }

  async function renderBrowse(params, search) {
    request?.abort();
    for (const key of keys) {
      if (form.elements[key]) form.elements[key].value = params.get(key) || "";
    }
    intro.hidden = search;
    listing.hidden = !search;
    document.body.dataset.screen = search ? "search" : "home";
    if (!search) return;

    const {signal} = request = new AbortController();
    const apiParams = new URLSearchParams();
    for (const key of [...keys, "page"]) {
      if (params.get(key)) apiParams.set(key, params.get(key));
    }
    const query = params.get("q");
    const section = params.get("section");
    heading.textContent = query ? "«" + query + "»" :
      section ? folderLabel(section) :
      params.get("collection") ? collectionName(params.get("collection")) : "Весь каталог";
    status.textContent = "Поиск…";
    matches.setAttribute("aria-busy", "true");
    matches.replaceChildren();
    pager.replaceChildren();
    try {
      const data = await getJSON("/api/items?" + apiParams, signal);
      if (signal.aborted) return;
      status.textContent = "Найдено " + number(data.total);
      if (data.results.length) {
        results(data, matches, {info, params, signal});
        if (data.pages > 1) {
          const queryState = Object.fromEntries(apiParams);
          if (data.page > 1) pager.append(link("Назад", browse({...queryState, page: data.page - 1})));
          pager.append(el("span", "", `${number(data.page)} из ${number(data.pages)}`));
          if (data.page < data.pages) pager.append(link("Далее", browse({...queryState, page: data.page + 1})));
        }
      } else {
        matches.append(el("p", "empty", "Проверь написание или убери часть фильтров. Поиск идёт по именам, путям и описаниям."));
      }
    } catch {
      if (!signal.aborted) {
        status.textContent = "Не удалось загрузить выдачу.";
        matches.append(button("Повторить", () => renderBrowse(params, search)));
      }
    } finally {
      if (!signal.aborted) matches.setAttribute("aria-busy", "false");
    }
  }
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const previous = new URLSearchParams(location.search);
    const values = {};
    for (const key of keys) values[key] = form.elements[key]?.value.trim() || (!form.elements[key] && previous.get(key)) || "";
    const address = browse(values);
    if (address === location.search) {
      renderBrowse(new URLSearchParams(address), true);
      return;
    }
    history.pushState(null, "", address);
    renderLocation();
  });
  form.addEventListener("change", (event) => {
    if (event.target instanceof HTMLSelectElement) form.requestSubmit();
  });
  window.addEventListener("popstate", renderLocation);
  renderLocation();
}
