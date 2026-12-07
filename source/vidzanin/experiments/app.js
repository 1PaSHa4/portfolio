"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("filters");
const comparison = byId("comparison");
const status = byId("status");
const gallery = byId("gallery-results");
const desk = byId("desk-results");
const dialog = byId("detail");
const views = [...document.querySelectorAll(".views button")];
const filters = ["q", "collection", "format", "sort"];
const numberFormat = new Intl.NumberFormat("ru");
const collectionNames = {
  books: "Книги",
  press: "Газеты и журналы",
  history: "История края",
  dictionaries: "Словари",
  audio: "Аудио",
  manuscripts: "Рукописи",
  linguistics: "Языкознание",
  images: "Изображения",
  video: "Видео",
  other: "Прочие файлы",
};

let state;
let listRequest;
let detailRequest;
let lastPage = 1;

function node(tag, className = "", content = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = content;
  return element;
}

function collectionName(key) {
  return Object.hasOwn(collectionNames, key) ? collectionNames[key] : key;
}

function readAddress() {
  const params = new URLSearchParams(location.search);
  const values = Object.fromEntries(filters.map((key) => [key, params.get(key) || ""]));
  const view = params.get("view");
  return {
    ...values,
    q: values.q.trim().slice(0, 160),
    page: Math.max(1, Number.parseInt(params.get("page"), 10) || 1),
    view: views.some((button) => button.dataset.view === view) ? view : "both",
  };
}

function queryParams() {
  const params = new URLSearchParams();
  for (const key of filters) {
    if (state[key]) params.set(key, state[key]);
  }
  if (state.page > 1) params.set("page", state.page);
  return params;
}

function saveAddress(method) {
  const params = queryParams();
  if (state.view !== "both") params.set("view", state.view);
  const path = location.pathname + (params.size ? "?" + params : "");
  if (path !== location.pathname + location.search) history[method](null, "", path);
}

function showView() {
  comparison.dataset.view = state.view;
  byId("gallery").hidden = state.view === "desk";
  byId("desk").hidden = state.view === "gallery";
  for (const button of views) button.setAttribute("aria-pressed", String(button.dataset.view === state.view));
}

function syncControls() {
  for (const key of filters) form.elements[key].value = state[key];
  byId("reset-filters").disabled = filters.every((key) => !state[key]);
  showView();
}

async function getJSON(path, signal) {
  const response = await fetch(path, {signal});
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function materialTitle(item) {
  return item.verified_title || item.title;
}

function imageURL(item) {
  if (/^[a-z]+$/.test(item.cover || "")) return `/covers/${item.cover}.jpg`;
  if (/^\/previews\/[a-f0-9]{20}-[a-f0-9]{12}\.jpg$/.test(item.preview || "")) return item.preview;
  return "";
}

function makeRecord(item, view) {
  const wrapper = node("li");
  const button = node("button", view === "gallery" ? "gallery-card" : "record-button");
  button.type = "button";
  button.dataset.item = item.id;
  const title = materialTitle(item);
  const format = item.format?.toUpperCase() || "—";
  const credit = [item.credit, item.year].filter(Boolean).join(" · ");

  if (view === "gallery") {
    const cover = node("span", "cover");
    cover.setAttribute("aria-hidden", "true");
    const source = imageURL(item);
    if (source) {
      const image = node("img");
      image.alt = "";
      image.loading = "lazy";
      image.src = source;
      image.addEventListener("error", () => { cover.textContent = format; }, {once: true});
      cover.append(image);
    } else {
      cover.textContent = format;
    }
    const copy = node("span", "card-text");
    copy.append(node("span", "card-title", title), node("span", "card-meta", credit || collectionName(item.collection)));
    button.append(cover, copy);
  } else {
    const copy = node("span", "record-copy");
    copy.append(node("span", "record-title", title));
    copy.append(node("span", "record-meta", [credit, collectionName(item.collection)].filter(Boolean).join(" · ")));
    button.append(copy, node("span", "record-format", format), node("span", "record-size", item.size_display || "—"));
  }
  wrapper.append(button);
  return wrapper;
}

function populateResults(items, message) {
  for (const [view, list] of [["gallery", gallery], ["desk", desk]]) {
    if (items.length) list.replaceChildren(...items.map((item) => makeRecord(item, view)));
    else list.replaceChildren(node("li", "panel-message", message));
    list.parentElement.scrollTop = 0;
  }
}

async function loadPage() {
  listRequest?.abort();
  const request = new AbortController();
  listRequest = request;
  comparison.setAttribute("aria-busy", "true");
  status.textContent = "Загружаем каталог…";
  try {
    const page = await getJSON("/api/items?" + queryParams(), request.signal);
    if (request.signal.aborted) return;
    state.page = page.page;
    lastPage = page.pages;
    saveAddress("replaceState");
    populateResults(page.results, "Совпадений нет. Попробуй изменить запрос или сбросить фильтры.");
    status.textContent = "Найдено " + numberFormat.format(page.total);
    byId("page-number").textContent = `${numberFormat.format(page.page)} из ${numberFormat.format(page.pages)}`;
    byId("previous").disabled = page.page <= 1;
    byId("next").disabled = page.page >= page.pages;
    byId("pagination").hidden = page.pages <= 1;
  } catch (error) {
    if (request.signal.aborted) return;
    populateResults([], "Выдача недоступна.");
    byId("pagination").hidden = true;
    status.textContent = "Не удалось загрузить каталог.";
    const retry = node("button", "retry", "Повторить");
    retry.type = "button";
    retry.addEventListener("click", loadPage);
    status.append(" ", retry);
  } finally {
    if (listRequest === request) comparison.setAttribute("aria-busy", "false");
  }
}

function applyFilters() {
  for (const key of filters) state[key] = form.elements[key].value.trim();
  state.page = 1;
  syncControls();
  saveAddress("pushState");
  loadPage();
}

function changePage(offset) {
  const page = Math.min(lastPage, Math.max(1, state.page + offset));
  if (page === state.page) return;
  state.page = page;
  saveAddress("pushState");
  loadPage();
}

function archiveLink(label, address, className) {
  if (!address) return null;
  const url = new URL(address, location.origin);
  if (url.host !== "vidzanin.komikyv.com" || !["http:", "https:"].includes(url.protocol)) return null;
  const link = node("a", className, label);
  link.href = url.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function renderDetail(item) {
  byId("detail-title").textContent = materialTitle(item);
  byId("detail-status").textContent = "";
  const layout = node("div", "detail-layout");
  const source = imageURL(item);
  if (source) {
    const image = node("img", "detail-image");
    image.alt = "Изображение из архива";
    image.src = source;
    image.addEventListener("error", () => {
      image.remove();
      layout.classList.add("no-image");
    }, {once: true});
    layout.append(image);
  } else {
    layout.classList.add("no-image");
  }
  const metadata = node("dl", "details");
  for (const [label, value] of [
    ["Автор", item.credit], ["Год", item.year], ["Коллекция", collectionName(item.collection)],
    ["Формат", item.format?.toUpperCase()], ["Размер", item.size_display],
    ["Изменён", item.modified], ["Путь", item.path],
  ]) {
    if (value) metadata.append(node("dt", "", label), node("dd", "", value));
  }
  layout.append(metadata);
  const links = node("div", "archive-links");
  for (const link of [
    archiveLink("Открыть файл", item.url, "source-link"),
    archiveLink("Открыть папку", item.listing_url, ""),
  ]) {
    if (link) links.append(link);
  }
  byId("detail-content").replaceChildren(layout, links);
}

async function openRecord(id) {
  if (!/^[a-f0-9]{20}$/.test(id)) return;
  detailRequest?.abort();
  const request = new AbortController();
  detailRequest = request;
  byId("detail-title").textContent = "Карточка файла";
  byId("detail-status").textContent = "Загружаем карточку…";
  byId("detail-content").replaceChildren();
  if (!dialog.open) dialog.showModal();
  try {
    const item = await getJSON("/api/item/" + id, request.signal);
    if (!request.signal.aborted && dialog.open) renderDetail(item);
  } catch (error) {
    if (!request.signal.aborted) byId("detail-status").textContent = "Не удалось загрузить карточку.";
  }
}

async function initialize() {
  state = readAddress();
  try {
    const info = await getJSON("/api/info");
    byId("snapshot").textContent = `Снимок от ${info.date.split("-").reverse().join(".")} · ${numberFormat.format(info.count)} файлов`;
    for (const collection of info.collections) {
      form.elements.collection.add(new Option(collectionName(collection.key), collection.key));
    }
    for (const format of info.formats) {
      form.elements.format.add(new Option(format.key.toUpperCase() || "Без расширения", format.key || "(none)"));
    }
  } catch (error) {
    byId("snapshot").textContent = "Сведения о снимке каталога недоступны.";
  }

  syncControls();
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    applyFilters();
  });
  form.addEventListener("change", (event) => {
    if (event.target instanceof HTMLSelectElement) applyFilters();
  });
  byId("reset-filters").addEventListener("click", () => {
    form.reset();
    applyFilters();
  });
  byId("previous").addEventListener("click", () => changePage(-1));
  byId("next").addEventListener("click", () => changePage(1));
  for (const button of views) {
    button.addEventListener("click", () => {
      state.view = button.dataset.view;
      showView();
      saveAddress("replaceState");
    });
  }
  comparison.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-item]");
    if (button) openRecord(button.dataset.item);
  });
  dialog.addEventListener("close", () => detailRequest?.abort());
  window.addEventListener("popstate", () => {
    state = readAddress();
    syncControls();
    loadPage();
  });
  loadPage();
}

initialize();
