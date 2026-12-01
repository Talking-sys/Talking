/* Street + house number in the speech feed. No tokens, no geocode from the browser. */
(function (root) {
  const RU_TYPES = "проспекте|проспекта|проспект|переулке|переулка|переулок|набережной|набережная|бульваре|бульвара|бульвар|площади|площадь|микрорайоне|микрорайон|шоссе|проезде|проезд|тупике|тупик|аллее|аллея|линии|линия|квартале|квартал|улице|улицу|улицы|улица|мкр|пр-кт|пр-т|пр-д|б-р|пер|наб|пл|ул|ш|пр";
  const EN_TYPES = "street|st|avenue|ave|boulevard|blvd|road|rd|drive|dr|lane|ln|way|court|ct|place|pl|terrace|ter|circle|cir|highway|hwy|parkway|pkwy";
  const HOUSE = "(?:дом|д\\.?)?\\s*(\\d{1,4}[А-Яа-яA-Za-z]?)";
  const NAME_RU = "([\\wЁёА-Яа-я][\\wЁёА-Яа-я.'\\-]{1,40}(?:\\s+[\\wЁёА-Яа-я][\\wЁёА-Яа-я.'\\-]{1,30}){0,3})";
  const NAME_EN = "([A-Za-z][A-Za-z0-9.'\\-]{1,40}(?:\\s+[A-Za-z][A-Za-z0-9.'\\-]{1,30}){0,4})";
  const RX = [
    { lang: "ru", re: new RegExp("((?:" + RU_TYPES + ")\\.?\\s+" + NAME_RU + "[,.]?\\s+" + HOUSE + ")", "gi") },
    { lang: "ru", re: new RegExp("(" + NAME_RU + "\\s+(?:" + RU_TYPES + ")\\.?[,.]?\\s+" + HOUSE + ")", "gi") },
    { lang: "en", re: new RegExp("((\\d{1,4}[A-Za-z]?)[,\\s]+" + NAME_EN + "\\s+(?:" + EN_TYPES + ")\\.?)", "gi") },
    { lang: "en", re: new RegExp("(" + NAME_EN + "\\s+(?:" + EN_TYPES + ")\\.?[,.]?\\s+(?:no\\.?\\s*)?(\\d{1,4}[A-Za-z]?))", "gi") },
  ];

  function detect(text) {
    const raw = String(text || "");
    const hits = [];
    RX.forEach((row) => {
      row.re.lastIndex = 0;
      let m;
      while ((m = row.re.exec(raw))) {
        hits.push({ text: m[1].trim(), start: m.index, end: m.index + m[1].length, lang: row.lang, geocoded: false });
        if (!row.re.global) break;
      }
    });
    hits.sort((a, b) => a.start - b.start || (b.end - b.start) - (a.end - a.start));
    const out = [];
    let last = -1;
    hits.forEach((h) => {
      if (h.start < last) return;
      out.push(h);
      last = h.end;
    });
    return out;
  }

  function guessPlatform() {
    const ua = navigator.userAgent || "";
    if (/iPhone|iPad|iPod/i.test(ua)) return "ios";
    if (/Android/i.test(ua)) return "android";
    return "web";
  }

  function navApps(query, lat, lon, platform) {
    const q = encodeURIComponent(String(query || "").trim());
    if (!q) return [];
    const plat = platform || guessPlatform();
    const has = lat != null && lon != null && isFinite(lat) && isFinite(lon);
    const ll = has ? (lat + "," + lon) : "";
    const apps = [];
    function add(id, label, url) { apps.push({ id, label, url }); }
    if (has) {
      add("google", "Google Maps", "https://maps.google.com/?q=" + ll + "(" + q + ")");
      add("yandex", "Яндекс Карты", "https://yandex.ru/maps/?ll=" + lon + "," + lat + "&z=17&text=" + q);
      add("yandexnavi", "Яндекс Навигатор", "https://yandex.ru/maps/?rtext=~" + lat + "," + lon + "&rtt=auto");
      add("waze", "Waze", "https://waze.com/ul?ll=" + ll + "&navigate=yes&q=" + q);
      add("twogis", "2GIS", "https://2gis.ru/geo/" + lon + "," + lat);
      if (plat !== "android") add("apple", "Apple Maps", "https://maps.apple.com/?ll=" + ll + "&q=" + q);
    } else {
      add("google", "Google Maps", "https://maps.google.com/?q=" + q);
      add("yandex", "Яндекс Карты", "https://yandex.ru/maps/?text=" + q);
      add("yandexnavi", "Яндекс Навигатор", "https://yandex.ru/maps/?text=" + q);
      add("waze", "Waze", "https://waze.com/ul?q=" + q + "&navigate=yes");
      add("twogis", "2GIS", "https://2gis.ru/search/" + q);
      if (plat !== "android") add("apple", "Apple Maps", "https://maps.apple.com/?q=" + q);
    }
    return apps;
  }

  function enabled() {
    try { return localStorage.getItem("address_detect") !== "0"; } catch (e) { return true; }
  }

  function setEnabled(on) {
    try { localStorage.setItem("address_detect", on ? "1" : "0"); } catch (e) { /* ignore */ }
  }

  function fill(el, text, addresses) {
    if (!el) return;
    el.textContent = "";
    const raw = String(text || "");
    if (!enabled() || !raw) {
      el.textContent = raw;
      return;
    }
    let hits = Array.isArray(addresses) ? addresses.slice() : [];
    if (!hits.length) hits = detect(raw).map((h) => Object.assign({ apps: navApps(h.text) }, h));
    hits = hits.filter((h) => typeof h.start === "number" && h.end > h.start);
    hits.sort((a, b) => a.start - b.start);
    let cursor = 0;
    hits.forEach((h) => {
      if (h.start < cursor || h.end > raw.length) return;
      if (h.start > cursor) el.appendChild(document.createTextNode(raw.slice(cursor, h.start)));
      const linked = (h.geocoded === true) || (h.geocoded !== false && (h.apps && h.apps.length));
      const span = document.createElement(linked ? "button" : "span");
      span.type = linked ? "button" : undefined;
      span.className = linked ? "addr-link" : "addr-miss";
      span.textContent = raw.slice(h.start, h.end);
      if (linked) {
        span.addEventListener("click", (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          openSheet(h);
        });
      }
      el.appendChild(span);
      cursor = h.end;
    });
    if (cursor < raw.length) el.appendChild(document.createTextNode(raw.slice(cursor)));
    if (!el.childNodes.length) el.textContent = raw;
  }

  function ensureSheet() {
    let sheet = document.getElementById("addrSheet");
    if (sheet) return sheet;
    sheet = document.createElement("div");
    sheet.id = "addrSheet";
    sheet.className = "addr-sheet";
    sheet.hidden = true;
    sheet.innerHTML = '<div class="addr-sheet-card" role="dialog" aria-modal="true" aria-labelledby="addrSheetTitle">' +
      '<p id="addrSheetTitle" class="addr-sheet-title"></p>' +
      '<div id="addrSheetApps" class="addr-sheet-apps"></div>' +
      '<button type="button" class="addr-sheet-cancel" id="addrSheetCancel">Отмена</button>' +
      "</div>";
    document.body.appendChild(sheet);
    sheet.addEventListener("click", (ev) => {
      if (ev.target === sheet) closeSheet();
    });
    const cancel = sheet.querySelector("#addrSheetCancel");
    if (cancel) cancel.addEventListener("click", closeSheet);
    return sheet;
  }

  function closeSheet() {
    const sheet = document.getElementById("addrSheet");
    if (sheet) sheet.hidden = true;
  }

  function openSheet(hit) {
    const apps = (hit.apps && hit.apps.length)
      ? hit.apps
      : navApps(hit.text || hit.label, hit.lat, hit.lon);
    if (!apps.length) return;
    const sheet = ensureSheet();
    sheet.querySelector("#addrSheetTitle").textContent = hit.text || hit.label || "";
    const box = sheet.querySelector("#addrSheetApps");
    box.textContent = "";
    apps.forEach((app) => {
      const a = document.createElement("a");
      a.className = "addr-app";
      a.href = app.url;
      a.rel = "noopener noreferrer";
      a.textContent = app.label;
      a.addEventListener("click", () => closeSheet());
      box.appendChild(a);
    });
    sheet.hidden = false;
  }

  function forField(addresses, field) {
    if (!Array.isArray(addresses)) return [];
    return addresses.filter((a) => !a.field || a.field === field);
  }

  root.TalkingAddresses = {
    detect, navApps, fill, openSheet, closeSheet, enabled, setEnabled, forField, guessPlatform,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);

if (typeof module === "object" && module.exports) {
  module.exports = globalThis.TalkingAddresses;
}
