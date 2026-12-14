"use strict";

function createKnowledgeLibrary({tracks, getStatus, switchTrack, getActiveTrack, render, closeMenu}) {
  const panel = document.getElementById("library");
  const treePanels = document.querySelectorAll(".about-profile, #overall, #sync, .legend, #rm");
  const topics = new Map(tracks.flatMap(track => track.groups.flatMap(group =>
    group.topics.map(topic => [topic.id, {topic, track, group}])
  )));
  const demo = new URLSearchParams(location.search).get("demo") === "1";
  const statuses = {pending:"Не начато", learning:"В процессе", done:"Сделано", skip:"Пропущено"};
  const failures = new Map();
  const slug = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
  const catalogHash = "#library";
  const root = demo ? "library/demo/" : "library/";
  let manifestRequest;
  let materials;
  let query = "";
  let currentHash;
  let currentTopic;

  function element(tag, value, className) {
    const node = document.createElement(tag);
    if(typeof value === "string") node.textContent = value;
    if(className) node.className = className;
    return node;
  }

  function link(label, href) {
    const node = element("a", label);
    node.href = href;
    return node;
  }

  function libraryLink(label, hash) {
    const node = link(label, hash);
    node.dataset.libraryLink = hash;
    return node;
  }

  function isOpen() {
    return location.hash === catalogHash || location.hash.startsWith(catalogHash + "/");
  }

  function lessonHash(id, section) {
    return `${catalogHash}/${id}${section ? "/" + section : ""}`;
  }

  async function readJson(path, cache = "default") {
    const response = await fetch(path, {cache});
    if(!response.ok) {
      const error = new Error("Library resource unavailable");
      error.status = response.status;
      throw error;
    }
    return response.json();
  }

  function loadManifest() {
    if(manifestRequest) return manifestRequest;
    manifestRequest = readJson(root + "manifest.json", "no-cache")
      .then(parseManifest)
      .catch(() => null)
      .then(index => {
        materials = index;
        return index;
      })
      .finally(() => { manifestRequest = null; });
    return manifestRequest;
  }

  function parseManifest(data) {
    if(!data || Array.isArray(data) || typeof data !== "object") throw new Error("Invalid library manifest");
    // Keep already-authored R1 test material readable during migration.
    const versioned = Object.hasOwn(data, "schemaVersion");
    if(versioned && (data.schemaVersion !== 1 || typeof data.release !== "string" ||
        !slug.test(data.release) || !data.lessons || typeof data.lessons !== "object" || Array.isArray(data.lessons))) {
      throw new Error("Invalid manifest version");
    }
    const release = versioned ? data.release : null;
    return {
      release,
      lessonBase: release ? root + "releases/" + release + "/" : demo ? root : root + "lessons/",
      assetBase: release ? root + "releases/" + release + "/" : "library/",
      titles: new Map(Object.entries(versioned ? data.lessons : data)
        .filter(([id, title]) => topics.has(id) && typeof title === "string" && title.trim())),
    };
  }

  function statusBadge(id) {
    const badge = element("span", "", "library-status");
    badge.dataset.topicStatus = id;
    updateStatus(badge);
    return badge;
  }

  function updateStatus(node) {
    const status = getStatus(topics.get(node.dataset.topicStatus).topic);
    node.dataset.status = Object.hasOwn(statuses, status) ? status : "pending";
    node.textContent = statuses[node.dataset.status];
  }

  function refreshStatuses() {
    panel.querySelectorAll("[data-topic-status]").forEach(updateStatus);
  }

  function renderCatalog() {
    const heading = element("h2", "Библиотека знаний");
    heading.tabIndex = -1;
    const searchLabel = element("label", "Поиск по названию");
    searchLabel.htmlFor = "library-search";
    const search = element("input");
    search.type = "search";
    search.id = "library-search";
    search.value = query;
    const counter = element("p", "", "library-count");
    counter.setAttribute("role", "status");
    const results = element("div", "", "library-results");
    panel.replaceChildren(heading, searchLabel, search, counter, results);

    function updateResults() {
      const needle = query.trim().normalize().toLocaleLowerCase();
      const matches = text => text.normalize().toLocaleLowerCase().includes(needle);
      let total = 0;
      const trackNodes = [];
      for(const track of tracks) {
        const trackNode = element("section", "", "library-track");
        trackNode.append(element("h3", track.name));
        trackNode.style.setProperty("--track-accent", `var(${track.accent})`);
        for(const group of track.groups) {
          const list = element("ul", "", "library-list");
          for(const topic of group.topics) {
            const title = materials?.titles.get(topic.id);
            if(!matches(topic.label) && !(title && matches(title))) continue;
            total++;
            const row = element("li");
            row.dataset.topicId = topic.id;
            const target = libraryLink(title || topic.label, lessonHash(topic.id));
            const failure = failures.get(topic.id);
            const availability = materials === undefined ? "Проверяем материал…" :
              materials === null ? "Доступность не определена" :
              !title ? "Материал готовится" :
              failure && failure.release === materials.release ? failure.label :
              demo ? "Тестовый материал" : "Материал доступен";
            row.append(target, statusBadge(topic.id), element("span", availability, "library-availability"));
            list.append(row);
          }
          if(list.childElementCount) trackNode.append(element("h4", group.name), list);
        }
        if(trackNode.childElementCount > 1) trackNodes.push(trackNode);
      }
      counter.textContent = `${total} из ${topics.size} тем`;
      results.replaceChildren(...trackNodes);
      if(!total) results.append(element("p", "Темы не найдены. Измените запрос.", "library-message"));
    }

    search.addEventListener("input", () => {
      query = search.value;
      updateResults();
    });
    updateResults();
    loadManifest().then(() => {
      if(panel.contains(results)) updateResults();
    });
  }

  function headingFocus(node) {
    node.focus({preventScroll:true});
    node.scrollIntoView({block:"start"});
  }

  function focusView(id) {
    panel.querySelector("h2").focus({preventScroll:true});
    if(id) panel.scrollIntoView({block:"start"});
    else window.scrollTo(0, 0);
  }

  function renderLesson(id) {
    const entry = topics.get(id);
    const nav = element("div", "", "library-lesson-nav");
    nav.append(libraryLink("К каталогу", catalogHash));
    if(entry) {
      const back = element("button", "К теме в дереве");
      back.type = "button";
      back.addEventListener("click", () => {
        const origin = history.state?.roadmapTree;
        openTrack(entry.track.id, id, origin?.topic === id ? origin.scroll : undefined);
      });
      nav.append(back);
    }
    const title = element("h2", entry?.topic.label || "Тема не найдена");
    title.tabIndex = -1;
    const body = element("div");
    panel.replaceChildren(nav, title);
    if(!entry) {
      panel.append(element("p", "Выберите тему в каталоге.", "library-message"));
      return;
    }
    const metadata = element("div", "", "library-lesson-meta");
    metadata.append(element("span", `${entry.track.name} › ${entry.group.name}`), statusBadge(id));
    panel.append(metadata, body);
    const sectionNotice = element("p", "", "library-section-notice");
    sectionNotice.setAttribute("role", "status");
    sectionNotice.hidden = true;
    body.before(sectionNotice);
    const message = element("p", "", "library-message");

    function showFailure(label) {
      message.textContent = label;
      const retry = element("button", "Повторить загрузку", "library-retry");
      retry.type = "button";
      retry.addEventListener("click", () => display(true));
      body.className = "";
      body.replaceChildren(message, retry);
    }

    async function display(retry = false) {
      body.className = "";
      message.textContent = "Загружаем материал…";
      body.replaceChildren(message);
      const index = await loadManifest();
      if(!panel.contains(body)) return;
      if(!index) {
        showFailure("Не удалось загрузить каталог материалов.");
        return;
      }
      if(!index.titles.has(id)) {
        title.textContent = entry.topic.label;
        message.textContent = "Материал готовится";
        return;
      }
      title.textContent = index.titles.get(id);
      const prior = failures.get(id);
      try {
        const reload = retry || prior?.release === index.release;
        const lesson = await readJson(index.lessonBase + id + ".json", reload ? "reload" : "default");
        if(!panel.contains(body)) return;
        if(index.release && (lesson?.schemaVersion !== 1 || lesson.release !== index.release || lesson.topicId !== id)) {
          throw new Error("Mismatched lesson identity");
        }
        renderMaterial(body, lesson, id, index);
        failures.delete(id);
        if(demo) body.prepend(element("p", "Тестовый материал. Пример оформления лекции.", "library-demo"));
        focusSection(location.hash.split("/")[2]);
        if(retry && !location.hash.split("/")[2]) title.focus({preventScroll:true});
      } catch(error) {
        if(!panel.contains(body)) return;
        failures.set(id, {
          release:index.release,
          label:error.status === 404 ? "Файл материала отсутствует" : "Ошибка загрузки материала",
        });
        showFailure("Не удалось загрузить материал.");
        if(retry) body.querySelector(".library-retry").focus();
      }
    }
    display();
  }

  function readList(value) {
    return Array.isArray(value) ? value : [];
  }

  function highlight(code, language) {
    const node = element("code");
    const supported = ["cpp", "c++", "c", "javascript", "js", "python", "json"];
    if(!supported.includes(language)) {
      node.textContent = code;
      return node;
    }
    const token = /\/\*[\s\S]*?\*\/|\/\/[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b(?:auto|bool|break|class|const|continue|def|else|false|for|if|int|let|namespace|null|return|std|struct|template|true|typename|void|while)\b|\b\d+(?:\.\d+)?\b/g;
    let cursor = 0;
    for(const match of code.matchAll(token)) {
      const text = match[0];
      node.append(code.slice(cursor, match.index));
      const type = text.startsWith("/") ? "comment" : /^["']/.test(text) ? "string" :
        /^\d/.test(text) ? "number" : "keyword";
      node.append(element("span", text, "library-code-" + type));
      cursor = match.index + text.length;
    }
    node.append(code.slice(cursor));
    return node;
  }

  function safeLink(record) {
    if(typeof record?.label !== "string" || typeof record.url !== "string") return null;
    try {
      const url = new URL(record.url);
      return url.protocol === "https:" ? link(record.label, url.href) : null;
    } catch {
      return null;
    }
  }

  const blocks = {
    text: block => element("p", block.text),
    list: block => {
      const list = element(block.ordered === true ? "ol" : "ul");
      for(const item of readList(block.items)) list.append(element("li", item));
      return list;
    },
    code: block => {
      const pre = element("pre");
      pre.append(highlight(typeof block.code === "string" ? block.code : "", block.language));
      pre.tabIndex = 0;
      if(typeof block.language === "string") pre.setAttribute("aria-label", "Код · " + block.language);
      return pre;
    },
    table: block => {
      const wrap = element("div", "", "library-table");
      wrap.tabIndex = 0;
      const table = element("table");
      if(typeof block.caption === "string") table.createCaption().textContent = block.caption;
      const head = table.createTHead().insertRow();
      for(const column of readList(block.columns)) {
        const cell = element("th", column);
        cell.scope = "col";
        head.append(cell);
      }
      const rows = table.createTBody();
      for(const values of readList(block.rows)) {
        const row = rows.insertRow();
        for(const text of readList(values)) row.append(element("td", text));
      }
      wrap.append(table);
      return wrap;
    },
    image: (block, index) => {
      if(typeof block.src !== "string" || !/^assets\/(?:[a-z0-9_-]+\/)*[a-z0-9_-]+\.(?:png|jpe?g|gif|webp|avif|svg)$/i.test(block.src)) return null;
      const figure = element("figure");
      const image = element("img");
      image.src = index.assetBase + block.src;
      image.alt = typeof block.alt === "string" ? block.alt : "";
      image.loading = "lazy";
      figure.append(image);
      if(typeof block.caption === "string") figure.append(element("figcaption", block.caption));
      return figure;
    },
    question: block => {
      const details = element("details");
      details.append(element("summary", block.prompt), element("p", block.answer));
      return details;
    },
    sources: block => {
      const list = element("ul");
      for(const record of readList(block.items)) {
        const source = safeLink(record);
        if(!source) continue;
        const item = element("li");
        item.append(source);
        list.append(item);
      }
      return list;
    },
    related: (block, index) => {
      const list = element("ul");
      for(const id of readList(block.ids)) {
        if(!topics.has(id)) continue;
        const item = element("li");
        item.append(libraryLink(index.titles.get(id) || topics.get(id).topic.label, lessonHash(id)));
        list.append(item);
      }
      return list;
    },
    links: block => {
      const list = element("ul");
      for(const item of readList(block.items)) {
        if(!topics.has(item?.topicId) || typeof item.label !== "string" ||
          (item.sectionId !== undefined && (typeof item.sectionId !== "string" || !slug.test(item.sectionId)))) continue;
        const row = element("li");
        row.append(libraryLink(item.label, lessonHash(item.topicId, item.sectionId)));
        list.append(row);
      }
      return list;
    },
  };

  function renderMaterial(body, lesson, id, index) {
    if(!Array.isArray(lesson?.sections) || !lesson.sections.length) throw new Error("Missing lesson sections");
    const article = element("article", "", "library-article");
    const toc = element("nav", "", "library-toc");
    toc.setAttribute("aria-label", "Оглавление");
    toc.append(element("p", "Оглавление"));
    const seen = new Set();
    function renderSections(sections, parent, level) {
      const list = element("ul");
      for(const section of sections) {
        if(typeof section?.id !== "string" || !slug.test(section.id) || seen.has(section.id) ||
          typeof section.title !== "string") throw new Error("Invalid lesson section");
        seen.add(section.id);
        const part = element("section", "", "library-part");
        const heading = element("h" + Math.min(level, 6), section.title);
        heading.id = "lesson-" + section.id;
        heading.tabIndex = -1;
        part.append(heading);
        const item = element("li");
        item.append(libraryLink(section.title, lessonHash(id, section.id)));
        for(const block of readList(section.blocks)) {
          if(!block || !Object.hasOwn(blocks, block.type)) continue;
          const content = blocks[block.type](block, index);
          if(content) part.append(content);
        }
        if(readList(section.sections).length) item.append(renderSections(section.sections, part, level + 1));
        list.append(item);
        parent.append(part);
      }
      return list;
    }
    toc.append(renderSections(lesson.sections, article, 3));
    body.className = "library-reading";
    body.replaceChildren(toc, article);
  }

  function focusSection(section) {
    if(!panel.querySelector(".library-article")) return;
    const heading = section && document.getElementById("lesson-" + section);
    panel.querySelectorAll(".library-toc a").forEach(node => {
      if(heading && node.dataset.libraryLink === location.hash) node.setAttribute("aria-current", "location");
      else node.removeAttribute("aria-current");
    });
    const notice = panel.querySelector(".library-section-notice");
    notice.hidden = !section || !!heading;
    notice.textContent = notice.hidden ? "" : "Раздел не найден. Выберите раздел в оглавлении.";
    if(heading) headingFocus(heading);
    else if(section) focusView(currentTopic);
  }

  function syncView({initial = false} = {}) {
    if(currentHash === location.hash) return;
    const wasOpen = currentHash?.startsWith(catalogHash);
    currentHash = location.hash;
    const open = isOpen();
    const [, id, section] = open ? currentHash.split("/") : [];
    if(open && wasOpen && id && id === currentTopic) {
      focusSection(section);
      if(!section) focusView(id);
      return;
    }
    currentTopic = id;
    panel.hidden = !open;
    treePanels.forEach(node => { node.hidden = open; });
    closeMenu();
    if(open) {
      if(id) renderLesson(id);
      else renderCatalog();
      render();
      focusView(id);
      return;
    }
    const destination = history.state?.roadmapTree;
    if(destination?.track && destination.track !== getActiveTrack() && tracks.some(track => track.id === destination.track)) {
      switchTrack(destination.track);
    } else {
      render();
    }
    if(initial) return;
    const target = destination?.topic && document.querySelector(`.node.sub[data-id="${CSS.escape(destination.topic)}"]`);
    if(target) target.focus({preventScroll:true});
    else document.querySelector('.tab[aria-selected="true"]')?.focus({preventScroll:true});
    if(typeof destination?.scroll === "number") window.scrollTo(0, destination.scroll);
    else (target || document.getElementById("tabs")).scrollIntoView({block:"center"});
  }

  function navigate(hash, state = history.state) {
    if(location.hash === hash) {
      if(isOpen()) focusSection(hash.split("/")[2]);
      return;
    }
    history.pushState(state, "", location.pathname + location.search + hash);
    syncView();
  }

  return {
    isOpen,
    refreshStatuses,
    start() {
      history.scrollRestoration = "manual";
      panel.addEventListener("click", event => {
        const target = event.target.closest("[data-library-link]");
        if(!target || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
        event.preventDefault();
        navigate(target.dataset.libraryLink);
      });
      window.addEventListener("popstate", syncView);
      window.addEventListener("hashchange", syncView);
      syncView({initial:true});
    },
    openCatalog() {
      if(!isOpen()) {
        const roadmapTree = {track:getActiveTrack(), scroll:window.scrollY};
        history.replaceState({roadmapTree}, "");
      }
      navigate(catalogHash);
    },
    openFromTree(id) {
      const roadmapTree = {track:getActiveTrack(), topic:id, scroll:window.scrollY};
      history.replaceState({roadmapTree}, "");
      navigate(lessonHash(id));
    },
    openTrack,
  };

  function openTrack(track, topic, scroll) {
    navigate("", {roadmapTree:{track, topic, scroll}});
  }
}
