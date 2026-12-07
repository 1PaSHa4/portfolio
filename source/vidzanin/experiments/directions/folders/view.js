import {browse, collectionName, el, folderLabel, format, image, link, number, recordButton, start} from "../catalog.js";

function folderLink(key, count, params = {}) {
  const row = link(folderLabel(key), browse({...params, section: key, page: null}), "folder-link");
  if (count != null) row.append(el("span", "folder-count", number(count)));
  return row;
}

function home(info) {
  const hero = document.querySelector("#folder-map");
  const pdf = info.sections.filter(({key}) => key.startsWith("pdf_"));
  const other = info.sections.filter(({key}) => !key.startsWith("pdf_"));
  for (const [label, group] of [["Разделы PDF", pdf], ["Другие разделы", other]]) {
    const children = group.map(({key, count}) => folderLink(key, count));
    hero.append(el("section", "folder-bank", el("h3", "", label), el("div", "folder-lines", ...children)));
  }
  const sidebar = document.querySelector("#folder-nav");
  const paths = ["pdf_kom", "pdf_koi", "pdf_hist", "linguistics", "manuscripts", "audio"];
  sidebar.append(el("h2", "", "Быстрый переход"));
  for (const key of paths) {
    const folder = info.sections.find((item) => item.key === key);
    if (folder) sidebar.append(folderLink(key, folder.count));
  }
  const sample = info.featured.find(({cover}) => cover === "traktor");
  if (sample) {
    sidebar.append(el("div", "directory-sample", image(sample),
      el("div", "", el("span", "", folderLabel(sample.section)), recordButton(sample)),
    ));
  }
}

function results({results: records}, root, {params}) {
  const grouped = new Map();
  for (const record of records) {
    if (!grouped.has(record.section)) grouped.set(record.section, []);
    grouped.get(record.section).push(record);
  }
  const query = Object.fromEntries(params);
  const sidebar = document.querySelector("#folder-nav");
  for (const entry of sidebar.querySelectorAll("a")) {
    const active = new URL(entry.href).searchParams.get("section") === params.get("section");
    if (active) entry.setAttribute("aria-current", "page");
    else entry.removeAttribute("aria-current");
  }
  for (const [section, items] of grouped) {
    const name = params.get("section") === section ? folderLabel(section) : folderLink(section, null, query);
    const rows = items.map((record) => {
      const code = el("span", "file-type", format(record.format));
      const specifics = el("span", "file-data", collectionName(record.collection));
      return el("li", "folder-file", code, recordButton(record), specifics);
    });
    root.append(el("section", "folder-group", el("h3", "", name), el("ul", "", ...rows)));
  }
}

start({home, results});
