"use strict";

const main = document.querySelector("#main");
const language = document.querySelector("#language");
const theme = document.querySelector("#theme");
const allowedOptions = ["q", "collection", "section", "format", "sort", "page"];
const collectionIcons = new Set(["books", "press", "history", "dictionaries", "audio", "manuscripts", "images", "video"]);
const sourceUrl = "http://vidzanin.komikyv.com/";
let lang = ["ru", "en", "kpv"].includes(localStorage.getItem("vd-lang")) ? localStorage.getItem("vd-lang") : "ru";
let view = localStorage.getItem("vd-view") === "list" ? "list" : "grid";
let info;
let request;
let lastHash;

const t = key => STRINGS[lang][key];
const escapeText = text => String(text ?? "").replace(/[&<>"']/g, char =>
  ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[char]);
const icon = name => `<svg class="glyph" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`;
const number = value => new Intl.NumberFormat(lang === "en" ? "en" : "ru").format(value);
const pluralRU = new Intl.PluralRules("ru");
const fileCount = count => {
  const noun = lang === "ru" ? {one: "файл", few: "файла", many: "файлов"}[pluralRU.select(count)] :
    lang === "en" && count === 1 ? "file" : t("files");
  return `${number(count)} ${noun}`;
};
const date = value => new Intl.DateTimeFormat(lang === "en" ? "en-GB" : "ru", {
  dateStyle: "long", timeZone: "UTC",
}).format(new Date(value + "T00:00:00Z"));
const sourceLink = (url, label, css = "") => `<a class="${css}" href="${escapeText(url)}" target="_blank" rel="noopener noreferrer">${label}</a>`;

function hash(page, values = {}) {
  const query = new URLSearchParams(Object.entries(values).filter(([, value]) => value));
  return `#${page}${query.size ? "?" + query.toString() : ""}`;
}

function route() {
  const [page, query] = (location.hash.slice(1) || "home").split("?");
  return {page, params: Object.fromEntries(new URLSearchParams(query))};
}

function setTheme(mode) {
  document.documentElement.dataset.theme = mode;
  const dark = mode === "dark";
  theme.innerHTML = icon(dark ? "sun" : "moon");
  theme.setAttribute("aria-label", t(dark ? "light" : "dark"));
  theme.title = theme.getAttribute("aria-label");
}

async function get(path, signal) {
  const response = await fetch(path, {signal});
  if (!response.ok) {
    const error = Error("Request failed");
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function shell(page) {
  document.documentElement.lang = lang;
  language.value = lang;
  language.setAttribute("aria-label", t("language"));
  document.querySelector("#skip").textContent = t("skip");
  setTheme(document.documentElement.dataset.theme);
  const active = page.startsWith("item/") ? "catalog" : page;
  document.querySelector("#nav").innerHTML = ["home", "catalog", "collections", "about"].map(key =>
    `<a href="#${key}"${active === key ? ' aria-current="page"' : ""}>${t(key)}</a>`).join("");
  document.querySelector("#footer").innerHTML =
    `<span>${t("prototype")}</span>${sourceLink(sourceUrl, t("official"))}`;
  document.title = page === "home" ? `Видзанін · ${t("hero")}` :
    `${t(active) || "Видзанін"} · Видзанін`;
}

function searchBox(query = "") {
  return `<div class="search">${icon("search")}
    <input type="search" name="q" maxlength="160" aria-label="${t("searchLabel")}" value="${escapeText(query)}"
           placeholder="${t("placeholder")}" enterkeyhint="search">
    <button>${t("search")}</button>
  </div>`;
}

function collections(rows) {
  return `<div class="collections">${rows.map(({key, count}) =>
    `<a class="collection" href="${hash("catalog", {collection: key})}">
       ${icon(collectionIcons.has(key) ? key : "file")}
       <span><strong>${t(key)}</strong><small>${fileCount(count)}</small></span>
     </a>`).join("")}</div>`;
}

const itemTitle = row => row.verified_title || row.title;
const fileFormat = format => format ? escapeText(format.toUpperCase()) : t("noFormat");
const sectionName = key => key === "/" ? t("root") : escapeText(key);
const coverImg = (row, lazy = false) => `<img src="${escapeText(row.cover ? "/covers/" + row.cover + ".jpg" : row.preview)}"
  alt=""${lazy ? ' loading="lazy"' : ""}>`;
const creditLine = row => [row.credit, row.year].filter(Boolean).map(escapeText).join(" · ");

function card(row, from = "#home") {
  const hasPreview = row.cover || row.preview;
  return `<article class="file-card${row.cover ? " cover-" + escapeText(row.cover) : ""}">
    <a href="${hash("item/" + row.id, {from})}">
      <div class="preview${hasPreview ? "" : " file-glyph"}">${hasPreview ? coverImg(row, true) : icon("file")}</div>
      <div class="card-meta">
        <small>${t(row.collection)} · ${fileFormat(row.format)}</small>
        <h3>${escapeText(itemTitle(row))}</h3>
        ${creditLine(row) ? `<p>${creditLine(row)}</p>` : ""}
      </div>
    </a>
  </article>`;
}

function home() {
  const picks = ["kyvbur", "pyd", "illia"].map(key => info.featured.find(row => row.cover === key)).filter(Boolean);
  main.innerHTML = `
    <section class="hero">
      <div class="hero-copy">
        <div class="kicker">${t("source")}</div>
        <h1>${t("hero")}</h1>
        <p class="hero-lede">${t("lede")}</p>
        <form data-search role="search">${searchBox()}</form>
        <p class="examples"><span>${t("try")}</span>
          ${["Гӧрд Печӧра", "Кывбуръяс", "Парма-юргӧм"].map(q =>
            `<a href="${hash("catalog", {q})}">${q}</a>`).join("")}
        </p>
      </div>
      ${picks.length ? `<figure class="hero-art">
        <div class="cover-stack">${picks.map(row =>
          `<a class="stack-cover" href="${hash("item/" + row.id)}" aria-label="${escapeText(itemTitle(row))}">${coverImg(row)}</a>`).join("")}</div>
        <figcaption>${t("covers")}</figcaption>
      </figure>` : ""}
    </section>
    <section class="home-section">
      <div class="section-head"><h2>${t("collections")}</h2><a href="#collections">${t("browse")}</a></div>
      ${collections(info.collections.slice(0, 6))}
    </section>
    <section class="home-section">
      <div class="section-head"><h2>${t("featured")}</h2><a href="#catalog">${t("allCatalog")}</a></div>
      <div class="card-grid">${info.featured.map(row => card(row)).join("")}</div>
    </section>
    <aside class="archive-note">
      <p>${t("indexNote")} <strong>${number(info.count)}</strong> · ${t("snapshot")} ${date(info.date)}</p>
      <a href="#about">${t("about")}</a>
    </aside>`;
}

function heading(title, lead = "") {
  return `<header class="page-heading"><h1>${title}</h1>${lead ? `<p>${lead}</p>` : ""}</header>`;
}

function field(name, label, options, current) {
  return `<label>${t(label)}<select name="${name}">${options.map(([value, text]) =>
    `<option value="${escapeText(value)}"${value === current ? " selected" : ""}>${text}</option>`).join("")}</select></label>`;
}

function catalogShell(params) {
  const filters = [
    field("collection", "collection", [["", t("allCollections")], ...info.collections.map(({key}) => [key, t(key)])], params.collection),
    field("section", "section", [["", t("allSections")], ...info.sections.map(({key}) => [key, sectionName(key)])], params.section),
    field("format", "format", [["", t("allFormats")], ...info.formats.map(({key}) => [key || "(none)", fileFormat(key)])], params.format),
    field("sort", "sort", [["", t(params.q ? "relevance" : "default")], ["title", t("titleSort")], ["recent", t("recent")]], params.sort),
  ].join("");
  main.innerHTML = heading(t("catalog")) + `
    <form class="catalog-form" role="search" data-search>
      ${searchBox(params.q)}
      <div class="filters">${filters}</div>
    </form>
    <div id="results"><p class="state" role="status">${t("loading")}</p></div>`;
}

function rowLink(row, from) {
  const credit = creditLine(row);
  return `<a class="row-link" href="${hash("item/" + row.id, {from})}">
    <strong>${escapeText(itemTitle(row))}${credit ? `<small>${credit}</small>` : ""}</strong>
    <small class="row-section">${t(row.collection)} · ${sectionName(row.section)}</small>
    <small>${fileFormat(row.format)}</small>
  </a>`;
}

function results(data, params, citationTitle = "") {
  const root = document.querySelector("#results");
  const from = hash("catalog", params);
  const pageLink = (page, label) => `<a href="${hash("catalog", {...params, page})}">${label}</a>`;
  const reset = Object.keys(params).some(key => ["q", "collection", "section", "format", "sort"].includes(key));
  root.innerHTML = `
    <div class="result-bar">
      <p aria-live="polite">${t("found")} <strong>${number(data.total)}</strong></p>
      <div class="result-actions">
        ${reset ? `<a href="#catalog">${t("clear")}</a>` : ""}
        ${["grid", "list"].map(key => `<button class="icon-button" type="button" data-view="${key}"
          aria-label="${t(key)}" title="${t(key)}" aria-pressed="${view === key}">${icon(key)}</button>`).join("")}
      </div>
    </div>
    ${data.results.length && citationTitle ? `<p class="state" role="status">${t("citationResults")} «${escapeText(citationTitle)}».</p>` : ""}
    ${data.results.length ? `<div class="${view === "list" ? "list-view" : "card-grid"}">
      ${data.results.map(row => view === "list" ? rowLink(row, from) : card(row, from)).join("")}</div>` :
      `<p class="state">${t("empty")}${citationTitle ? ` ${t("citationEmpty")} «${escapeText(citationTitle)}».` : ""}
      ${params.q ? `<br>${t("emptyScope")}` : ""}</p>`}
    ${data.pages > 1 ? `<nav class="pagination" aria-label="${t("page")}">
      ${data.page > 1 ? pageLink(data.page - 1, t("previous")) : ""}
      <span>${t("page")} ${number(data.page)} ${t("of")} ${number(data.pages)}</span>
      ${data.page < data.pages ? pageLink(data.page + 1, t("next")) : ""}
    </nav>` : ""}`;
  root.querySelectorAll("[data-view]").forEach(button => button.addEventListener("click", () => {
    view = button.dataset.view;
    localStorage.setItem("vd-view", view);
    results(data, params, citationTitle);
    root.querySelector(`[data-view="${view}"]`).focus();
  }));
}

function quotedCitationTitle(query = "") {
  const match = /^(?:«([^»]+)»|“([^”]+)”|"([^"]+)")[.,]?\s+.*\b(?:18|19|20)\d{2}\b/su.exec(query.trim());
  return (match?.[1] || match?.[2] || match?.[3] || "").trim();
}

async function loadPreview(id, signal) {
  const figure = document.querySelector("#auto-preview");
  try {
    const response = await fetch("/api/preview/" + id, {method: "POST", signal});
    const data = response.ok ? await response.json() : {};
    if (signal.aborted) return;
    if (data.preview) {
      figure.innerHTML = coverImg(data) + `<figcaption>${t("firstPage")}</figcaption>`;
    } else {
      figure.firstElementChild.textContent = t(response.status === 429 ? "previewBusy" : "previewUnavailable");
    }
  } catch {
    if (!signal.aborted) figure.firstElementChild.textContent = t("previewUnavailable");
  }
}

function detail(row, from, signal) {
  const back = typeof from === "string" && /^#catalog(?:\?|$)/.test(from) ? from : from === "#home" ? from : "#catalog";
  const hasPreview = row.cover || row.preview;
  const canGenerate = !hasPreview && info.auto_preview && row.format === "pdf";
  const meta = [
    [t("fileName"), escapeText(row.title)],
    [t("format"), fileFormat(row.format)],
    [t("size"), `${row.size_exact ? "" : t("approx") + " "}${escapeText(row.size_display)}`],
    [t("modified"), escapeText(row.modified.replace("T", " "))],
    [t("path"), escapeText(row.path)],
  ];
  document.title = `${itemTitle(row)} · Видзанін`;
  main.innerHTML = `<article class="detail">
    ${hasPreview ? `<figure class="detail-cover">${coverImg(row)}<figcaption>${t("firstPage")}</figcaption></figure>` : ""}
    ${canGenerate ? `<figure class="detail-cover" id="auto-preview"><p role="status">${t("previewLoading")}</p></figure>` : ""}
    <div class="detail-content">
      <a href="${escapeText(back)}" class="back">${t(back === "#home" ? "returnHome" : "returnTo")}</a>
      <p class="kicker">${t(row.collection)}</p>
      <h1>${escapeText(itemTitle(row))}</h1>
      ${creditLine(row) ? `<p class="lede">${creditLine(row)}</p>` : ""}
      <p class="lede">${t(row.verified_title ? "titleNote" : "fileNote")}</p>
      <div class="detail-actions">${sourceLink(row.url, t("openFile"), "button")}
        ${sourceLink(row.listing_url, t("openFolder"), "button secondary")}</div>
      <p class="source-note">${t("httpNote")}</p>
      <dl>${meta.map(([label, value]) => `<dt>${label}</dt><dd>${value}</dd>`).join("")}</dl>
    </div>
  </article>`;
  if (!hasPreview && !canGenerate) main.firstElementChild.classList.add("text-detail");
  if (canGenerate) loadPreview(row.id, signal);
}

function about() {
  main.innerHTML = `<section class="about">
    ${heading(t("about"))}
    ${lang === "kpv" ? `<p lang="ru">${t("komiNote")}</p>` : ""}
    <div lang="${lang === "en" ? "en" : "ru"}">
      <p>${t("aboutIntro")}</p>
      <h2>${t("coverage")}</h2>
      <p>${t("snapshot")} ${date(info.date)}. ${number(info.count)} ${lang === "kpv" ? RU.files : t("files")}.
         ${t("listed")} ${number(info.listed)} / ${number(info.directories)}.</p>
      <p>${t("access")}</p>
      <ul>${info.failed.map(row => `<li>${sourceLink(row.url, escapeText(new URL(row.url).pathname))} · HTTP ${row.status}</li>`).join("")}</ul>
      <h2>${t("method")}</h2><p>${t("searchAbout")}</p>
      <h2>${t("metadata")}</h2><p>${t("metadataAbout")}</p>
      <p>${t("accessAbout")}</p>
      <p>${sourceLink(sourceUrl, t("official"))}</p>
    </div>
  </section>`;
}

function showError(root, message, retry = false) {
  root.innerHTML = `<div class="state" role="status">${message}
    ${retry ? `<button class="button" type="button" data-retry>${t("retry")}</button>` :
      `<a href="#catalog">${t("returnTo")}</a>`}</div>`;
}

async function render({keepScroll = false} = {}) {
  request?.abort();
  request = new AbortController();
  const {signal} = request;
  const {page, params} = route();
  const didNavigate = lastHash !== location.hash;
  lastHash = location.hash;
  shell(page);
  if (!keepScroll && didNavigate) window.scrollTo(0, 0);
  try {
    if (!info) info = await get("/api/info", signal);
    if (signal.aborted) return;
    if (page === "home") {
      home();
    } else if (page === "collections") {
      main.innerHTML = heading(t("collections")) + collections(info.collections);
    } else if (page === "about") {
      about();
    } else if (page === "catalog") {
      const clean = Object.fromEntries(allowedOptions.filter(key => params[key]).map(key => [key, params[key]]));
      catalogShell(clean);
      let data = await get("/api/items?" + new URLSearchParams(clean), signal);
      const citationTitle = data.total === 0 ? quotedCitationTitle(clean.q) : "";
      if (citationTitle && !signal.aborted) {
        data = await get("/api/items?" + new URLSearchParams({...clean, q: citationTitle}), signal);
      }
      if (!signal.aborted) results(data, clean, citationTitle);
    } else if (/^item\/[a-f0-9]{20}$/.test(page)) {
      main.innerHTML = `<p class="state" role="status">${t("loading")}</p>`;
      const row = await get("/api/" + page, signal);
      if (!signal.aborted) detail(row, params.from, signal);
    } else {
      showError(main, t("missing"));
    }
  } catch (error) {
    if (signal.aborted) return;
    showError(document.querySelector("#results") || main,
      t(error.status === 404 ? "missing" : "error"), error.status !== 404);
  }
}

function search(form) {
  const params = Object.fromEntries(new FormData(form));
  params.q = params.q.trim();
  const target = hash("catalog", params);
  if (location.hash !== target) location.hash = target;
}

main.addEventListener("submit", event => {
  if (!event.target.matches("[data-search]")) return;
  event.preventDefault();
  search(event.target);
});
main.addEventListener("change", event => {
  if (event.target.matches(".filters select")) search(event.target.form);
});
main.addEventListener("click", event => {
  if (event.target.matches("[data-retry]")) render();
});
document.querySelector("#skip").addEventListener("click", event => {
  event.preventDefault();
  main.focus();
  main.scrollIntoView();
});
language.addEventListener("change", () => {
  lang = language.value;
  localStorage.setItem("vd-lang", lang);
  render({keepScroll: true});
});
theme.addEventListener("click", () => {
  const mode = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("vd-theme", mode);
  setTheme(mode);
});
window.addEventListener("hashchange", () => render());

setTheme(localStorage.getItem("vd-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
render();
