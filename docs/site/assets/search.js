(function () {
  "use strict";
  var input = document.querySelector("[data-search-input]");
  var panel = document.querySelector("[data-search-results]");
  if (!input || !panel) return;
  var root = input.getAttribute("data-root") || "";
  var indexUrl = input.getAttribute("data-index") || "search-index.json";
  var entries = null;
  var loading = null;
  var active = -1;

  function load() {
    if (entries) return Promise.resolve(entries);
    if (!loading) {
      loading = fetch(indexUrl, { credentials: "omit" })
        .then(function (response) {
          if (!response.ok) throw new Error("index " + response.status);
          return response.json();
        })
        .then(function (data) {
          entries = Array.isArray(data.pages) ? data.pages : [];
          return entries;
        })
        .catch(function () { entries = []; return entries; });
    }
    return loading;
  }

  function hrefFor(entry, hash) {
    var base = entry.slug === "index" ? root + "index.html" : root + "docs/" + entry.slug + ".html";
    return hash ? base + "#" + hash : base;
  }

  function snippet(text, terms) {
    var lower = text.toLowerCase();
    var at = -1;
    for (var i = 0; i < terms.length; i++) {
      var pos = lower.indexOf(terms[i]);
      if (pos !== -1 && (at === -1 || pos < at)) at = pos;
    }
    if (at === -1) at = 0;
    var start = Math.max(0, at - 40);
    var out = text.slice(start, start + 130).replace(/\s+/g, " ").trim();
    return (start > 0 ? "…" : "") + out + (text.length > start + 130 ? "…" : "");
  }

  function render(list, terms) {
    panel.textContent = "";
    if (!list.length) {
      var empty = document.createElement("div");
      empty.className = "sr-empty";
      empty.textContent = "没有匹配的文档";
      panel.appendChild(empty);
      panel.hidden = false;
      return;
    }
    list.forEach(function (item) {
      var link = document.createElement("a");
      link.href = hrefFor(item.entry, item.hash);
      var title = document.createElement("span");
      title.className = "sr-title";
      title.textContent = item.title;
      var snip = document.createElement("span");
      snip.className = "sr-snippet";
      snip.textContent = snippet(item.text, terms);
      link.appendChild(title);
      link.appendChild(snip);
      panel.appendChild(link);
    });
    panel.hidden = false;
    active = -1;
  }

  function search(query) {
    var terms = query.toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) { panel.hidden = true; panel.textContent = ""; return; }
    load().then(function (pages) {
      var hits = [];
      pages.forEach(function (entry) {
        var title = (entry.title || "").toLowerCase();
        var body = (entry.text || "").toLowerCase();
        var headText = (entry.headings || []).map(function (h) { return h.text; }).join(" ").toLowerCase();
        var score = 0;
        var matched = 0;
        terms.forEach(function (term) {
          if (title.indexOf(term) !== -1) { score += 12; matched++; }
          if (headText.indexOf(term) !== -1) { score += 6; matched++; }
          if (body.indexOf(term) !== -1) { score += 2; matched++; }
        });
        if (!matched) return;
        var hash = null;
        var headingHit = (entry.headings || []).find(function (h) {
          return terms.some(function (t) { return h.text.toLowerCase().indexOf(t) !== -1; });
        });
        if (headingHit && title.indexOf(terms[0]) === -1) hash = headingHit.id;
        hits.push({
          entry: entry,
          score: score,
          hash: hash,
          title: headingHit && hash ? entry.title + " · " + headingHit.text : entry.title,
          text: entry.text || ""
        });
      });
      hits.sort(function (a, b) { return b.score - a.score; });
      render(hits.slice(0, 8), terms);
    });
  }

  var timer = null;
  input.addEventListener("input", function () {
    window.clearTimeout(timer);
    var value = input.value;
    timer = window.setTimeout(function () { search(value); }, 120);
  });
  input.addEventListener("keydown", function (event) {
    var links = panel.querySelectorAll("a");
    if (event.key === "ArrowDown" && links.length) {
      event.preventDefault();
      active = (active + 1) % links.length;
      links.forEach(function (a, i) { a.setAttribute("aria-selected", i === active ? "true" : "false"); });
    } else if (event.key === "ArrowUp" && links.length) {
      event.preventDefault();
      active = (active - 1 + links.length) % links.length;
      links.forEach(function (a, i) { a.setAttribute("aria-selected", i === active ? "true" : "false"); });
    } else if (event.key === "Enter" && active >= 0 && links[active]) {
      event.preventDefault();
      links[active].click();
    } else if (event.key === "Escape") {
      panel.hidden = true;
      input.blur();
    }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "/" && document.activeElement !== input && !event.metaKey && !event.ctrlKey && !event.altKey) {
      var tag = (document.activeElement && document.activeElement.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      event.preventDefault();
      input.focus();
    }
  });
  document.addEventListener("click", function (event) {
    if (!panel.contains(event.target) && event.target !== input) panel.hidden = true;
  });
})();
