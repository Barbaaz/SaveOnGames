// The game page (templates/game.html). A file, not inline: the site's CSP only runs scripts from files.
const GAME_ID = Number(document.body.dataset.gameId);
// t(), eur, LOCALE: static/i18n.js
const fmtDate = d => new Date(d).toLocaleDateString(LOCALE);
const fmtDateTime = d => new Date(d).toLocaleString(LOCALE, { dateStyle: "short", timeStyle: "short" });

let game, history, stores = {}, rangeDays = 90;
const charts = [];
const SHOTS_SHOWN = 4;      // pictures shown before "more"

function css(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function storeColor(slug) {
    const slot = stores[slug]?.color_slot || 6;
    return css(`--series-${Math.min(slot, 6)}`);
}

async function load() {
    try {
        const [g, h, s] = await Promise.all([
            fetch(`/api/games/${GAME_ID}`).then(r => r.ok ? r.json() : Promise.reject(r.status)),
            fetch(`/api/games/${GAME_ID}/prices?days=3650`).then(r => r.json()),
            fetch(`/api/stores`).then(r => r.json()),
        ]);
        game = g; history = h;
        s.forEach(store => stores[store.slug] = store);
        render();
    } catch (status) {
        document.getElementById("error").textContent =
            status === 404 ? t("game_not_found") : t("game_load_error");
        document.getElementById("error").classList.remove("d-none");
    }
    document.getElementById("loading").classList.add("d-none");
}

function render() {
    document.title = `${localName(game, "title")} (${game.platform}) · SaveOnGames`;
    document.getElementById("title").textContent = localName(game, "title");
    document.getElementById("platform").textContent = game.platform_name;

    // Upcoming games: announced release date ("31/12" means only the year is known)
    if (game.release_date && new Date(game.release_date + "T23:59:59") >= new Date()) {
        const [y, m, d] = game.release_date.split("-");
        const release = document.getElementById("release");
        release.textContent = game.date_is_estimate ? t("release_tba", { year: y }) : t("release_on", { date: fmtDate(`${y}-${m}-${d}T12:00:00`) });
        release.classList.remove("d-none");
    }

    // the stores' photo in the site's order, else IGDB's cover (game_service: picture), else any photo
    const cover = game.picture || game.image || game.editions.flatMap(e => e.offers).find(o => o.image)?.image
        || (game.cover_image_id ? igdbImage(game.cover_image_id, "t_cover_big") : null);
    const coverImg = document.getElementById("cover");
    if (cover) {
        coverImg.src = cover;
        // opens the viewer (openViewer) as the other pictures, IGDB's cover at its full size
        coverImg.tabIndex = 0;
        coverImg.setAttribute("role", "button");
        coverImg.setAttribute("aria-label", t("view_pictures"));
        coverImg.dataset.view = cover.includes("/t_cover_big/") ? cover.replace("/t_cover_big/", "/t_original/") : cover;
    }
    else coverImg.remove();      // no empty space
    document.getElementById("game").classList.toggle("no-cover", !cover);

    renderFacts();
    renderOtherPlatforms();
    renderAbout();

    const firstDate = history.flatMap(o => o.history).map(p => p.date).sort()[0];
    document.getElementById("history-note").textContent = firstDate
        ? t("tracked_since", { date: fmtDate(firstDate) })
        : "";
    document.getElementById("history").classList.toggle("d-none", !firstDate);

    // Each edition in three places: its stores in the buy box, what it includes beside the cover,
    // its price history at the bottom; the edition chips show one edition everywhere
    const parts = { editions: renderEdition, "edition-info": editionInfoPanel, "history-charts": chartPanel };
    for (const [id, make] of Object.entries(parts)) {
        const container = document.getElementById(id);
        container.innerHTML = "";
        game.editions.forEach((edition, i) => container.appendChild(make(edition, i)));
    }
    drawCharts();
    renderEditionChips();
    loadMarket();
    // players' reviews are of games; a console has none (core/hardware.py)
    const isGame = (game.kind || "game") === "game";
    document.getElementById("reviews").classList.toggle("d-none", !isGame);
    if (isGame) loadReviewsOnce();
    document.querySelector('#about [data-i18n="about"]').textContent = t(isGame ? "about" : "about_product");
    if (!isGame) {
        document.getElementById("sell-link").textContent = t("market_sell_this_product");
        document.getElementById("market-empty").textContent = t("market_empty_product");
    }
    fillCollectionButtons();

    document.getElementById("game").classList.remove("d-none");
}

// The buy box's top: "Melhor preço · Deluxe Edition 69,99 € · Mega Mania [Ver na Mega Mania]",
// the chosen edition's cheapest new copy in stock (sold out everywhere: said so)
function renderPriceSummary(edition) {
    const best = edition.offers.filter(o => o.in_stock && o.condition === "new").sort((a, b) => a.price - b.price)[0];
    const name = game.editions.length > 1 ? ` · ${esc(localName(edition))}` : "";
    document.getElementById("price-summary").innerHTML = best ? `
        <div class="buy-label">${esc(t("best_price"))}${name}</div>
        <div class="best-price">${eur.format(best.price)}</div>
        <div class="text-body-secondary">${esc(storeName(best.store))} · ${t("in_stock")}
            ${edition.at_historical_low ? `<span class="badge badge-critics ms-1">${t("lowest_ever_now")}</span>` : ""}</div>
        <a href="${esc(best.url)}" target="_blank" rel="noopener" class="btn btn-primary w-100 mt-3">${esc(t("view_at", { store: storeName(best.store) }))}</a>`
        : `<div class="buy-label">${esc(t("best_price"))}${name}</div><div class="best-price text-body-secondary">${t("sold_out")}</div>`;
}

// One edition on screen at a time (first the one with the best price in stock), a chip each when
// there are several. Its chart was drawn while hidden, so the charts are resized when shown
function renderEditionChips() {
    const box = document.getElementById("edition-chips");
    const several = game.editions.length > 1;
    document.getElementById("edition-pick").classList.toggle("d-none", !several);
    const cheapest = e => Math.min(...e.offers.filter(o => o.in_stock).map(o => o.price));
    const first = game.editions.reduce((best, e, i) => cheapest(e) < cheapest(game.editions[best]) ? i : best, 0);
    box.innerHTML = several ? game.editions.map((e, i) => `
        <button type="button" class="chip-btn" data-show-edition="${i}" aria-pressed="false"
            aria-controls="edition-${i}">${esc(localName(e))}</button>`).join("") : "";
    const panels = [...document.querySelectorAll("[data-edition-index]")];
    const show = i => {
        panels.forEach(p => p.hidden = Number(p.dataset.editionIndex) !== i);
        box.querySelectorAll("[data-show-edition]").forEach(b => b.setAttribute("aria-pressed", Number(b.dataset.showEdition) === i));
        renderPriceSummary(game.editions[i]);
        document.getElementById("history-edition").textContent = several ? localName(game.editions[i]) : "";
        charts.forEach(c => c.resize());
    };
    box.querySelectorAll("[data-show-edition]").forEach(b => b.onclick = () => show(Number(b.dataset.showEdition)));
    show(first);
}

// "Também para Xbox Series X|S, desde 47,89 €": the same game on our other platforms
function renderOtherPlatforms() {
    const others = game.other_platforms || [];
    document.getElementById("other-platforms").innerHTML = others.length ? `${t("also_for")} ${others.map(o =>
        `<a href="/game/${o.game_id}">${esc(o.platform_name)}</a>${o.best_price != null ? `, ${t("from_price", { price: eur.format(o.best_price) })}` : ""}`).join(" · ")}` : "";
}

function igdbImage(id, size) {
    return `https://images.igdb.com/igdb/image/upload/${size}/${encodeURIComponent(id)}.jpg`;
}

// PEGI, genres and facts (publisher, developer, release, rating) from IGDB, with the
// stores' data sheet filling the gaps
function renderFacts() {
    const sd = game.store_details || {};
    if (game.pegi) {
        const pegi = document.getElementById("pegi");
        pegi.textContent = `PEGI ${game.pegi}`;
        pegi.classList.remove("d-none");
    }

    const released = game.first_release_date;
    if (released && new Date(released + "T12:00:00") <= new Date()) {
        const year = document.getElementById("year");
        year.textContent = released.slice(0, 4);
        year.classList.remove("d-none");
    }

    const genres = (game.genres || sd["Género"] || "").split(",").map(g => g.trim()).filter(Boolean);
    document.getElementById("genres").innerHTML =
        genres.map(g => `<span class="badge badge-soft">${esc(g)}</span>`).join("");
    if (game.rating) {
        const critics = document.getElementById("critics");
        critics.textContent = `${t("critics_score")} ${game.rating}/100 · ${t("critics_source", { count: game.rating_count })}`;
        critics.classList.remove("d-none");
    }

    const facts = [
        [t("publisher"), game.publishers || sd["Editora"]],
        [t("developer"), game.developers || sd["Produtora"]],
        [t("released"), released && new Date(released + "T12:00:00") <= new Date() ? fmtDate(released + "T12:00:00") : null],
        [t("time_to_beat"), timeToBeat()],
    ].filter(([, value]) => value);
    document.getElementById("facts").innerHTML =
        facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
}

// "História ~25 h · Com extras ~40 h · 100% ~60 h (IGDB, 31 jogadores)": IGDB players' times
function timeToBeat() {
    const hours = seconds => seconds ? `~${fmtNumber(Math.max(1, Math.round(seconds / 3600)))} h` : null;
    const parts = [["ttb_hastily", game.ttb_hastily], ["ttb_normally", game.ttb_normally], ["ttb_completely", game.ttb_completely]]
        .filter(([, s]) => s).map(([key, s]) => `${t(key)} ${hours(s)}`);
    return parts.length ? `${parts.join(" · ")} (${t("ttb_source", { count: game.ttb_count || 0 })})` : null;
}

// The store's Portuguese description of the standard edition if there is one; otherwise
// the longest store description; IGDB's English summary shown too (or on its own)
function renderAbout() {
    const parts = [];
    const storeText = aboutStoreText();

    const store = storeText && { text: storeText.text, label: t(LANG === "pt" ? "store_description" : "store_description_pt", { store: storeName(storeText.store) }) };
    const igdb = game.summary && { text: game.summary, label: t("igdb_summary") };
    const [main, extra] = LANG === "pt" ? [store || igdb, store && igdb] : [igdb || store, igdb && store];

    if (main) {
        parts.push(`${clampedText(main.text, 6)}<div class="small text-body-secondary mt-1">${esc(main.label)}</div>`);
    }
    if (extra) {
        parts.push(`<details class="mt-2"><summary class="small">${esc(extra.label)}</summary>
            <div class="mt-1">${clampedText(extra.text, 4)}</div></details>`);
    }

    // IGDB's screenshots; for games IGDB doesn't have, the stores' photos of the standard edition
    // full: the largest IGDB has, for the viewer's zoom
    const shots = (game.screenshot_ids || []).map(id => ({ full: igdbImage(id, "t_original"), small: igdbImage(id, "t_screenshot_med") }));
    const standardPhotos = game.editions.find(e => e.name === "Standard")?.photos || [];
    const pictures = shots.length ? shots : standardPhotos.map(p => ({ full: p.url, small: p.url }));
    const grid = document.getElementById("screenshots");
    grid.classList.toggle("store-photos", !shots.length);
    grid.innerHTML = pictures.map((p, i) => `
        <a href="${esc(p.full)}" data-view="${esc(p.full)}" target="_blank" rel="noopener" ${i >= SHOTS_SHOWN ? "hidden" : ""}>
            <img src="${esc(p.small)}" alt="${t("screenshot")}" loading="lazy"></a>`).join("");
    const more = document.getElementById("shots-more");
    more.textContent = t("more_pictures", { count: pictures.length - SHOTS_SHOWN });
    more.classList.toggle("d-none", pictures.length <= SHOTS_SHOWN);
    more.onclick = () => {
        grid.querySelectorAll("a[hidden]").forEach(a => a.hidden = false);
        more.classList.add("d-none");
    };
    // the first pictures under the cover too, as small squares
    document.getElementById("cover-thumbs").innerHTML = shots.slice(0, 4).map(p => `
        <a href="${esc(p.full)}" data-view="${esc(p.full)}" target="_blank" rel="noopener"><img src="${esc(p.small)}" alt="${t("screenshot")}" loading="lazy"></a>`).join("");

    renderVideos();

    document.getElementById("about-text").innerHTML = parts.join("");
    document.getElementById("igdb-credit").classList.toggle("d-none", !game.igdb_id);
    const hasFacts = Boolean(document.getElementById("facts").children.length);
    document.getElementById("about").classList.toggle("d-none", !hasFacts && !parts.length);
    document.getElementById("media").classList.toggle("d-none", !pictures.length && !game.videos.length);
    bindClampToggles(document.getElementById("about"));
}

// The picture viewer (user, 2026-10-22): a click on any picture of the page ([data-view]: the cover, IGDB's
// pictures, the chosen edition's photos) opens them all large, from that one. A picture larger than the screen
// zooms to its own size where it's clicked and is dragged around (a finger scrolls it); a ctrl / middle click
// still opens it in a new tab.
const viewer = { list: [], index: 0, opener: null };

function viewerPictures() {
    // in the page's order, once each (the thumbnails under the cover repeat the first pictures); an edition
    // the chips hide doesn't count
    const seen = new Map();
    document.querySelectorAll("#game [data-view]").forEach(el => {
        if (el.closest("[data-edition-index][hidden]") || seen.has(el.dataset.view)) return;
        const img = el.tagName === "IMG" ? el : el.querySelector("img");
        seen.set(el.dataset.view, { full: el.dataset.view, small: img?.src || el.dataset.view, alt: img?.alt || "" });
    });
    return [...seen.values()];
}

function openViewer(el) {
    viewer.list = viewerPictures();
    viewer.opener = el;
    document.getElementById("viewer-thumbs").innerHTML = viewer.list.map((p, i) => `
        <button type="button" data-picture="${i}" aria-label="${esc(t("picture_n", { n: i + 1 }))}">
            <img src="${esc(p.small)}" alt="" loading="lazy"></button>`).join("");
    const single = viewer.list.length < 2;
    ["viewer-prev", "viewer-next", "viewer-thumbs"].forEach(id => document.getElementById(id).hidden = single);
    document.getElementById("viewer").showModal();
    showPicture(Math.max(0, viewer.list.findIndex(p => p.full === el.dataset.view)));
    document.getElementById("viewer-close").focus();
}

function showPicture(i) {
    const n = viewer.list.length;
    viewer.index = (i + n) % n;
    const picture = viewer.list[viewer.index];
    const stage = document.getElementById("viewer-stage"), img = document.getElementById("viewer-img");
    setZoom(false);
    stage.classList.remove("zoomable");
    document.getElementById("viewer-zoom").hidden = true;
    img.removeAttribute("src");           // not the last picture while the next one loads
    img.alt = picture.alt;
    img.src = picture.full;
    document.getElementById("viewer-count").textContent = n > 1 ? t("picture_count", { n: viewer.index + 1, count: n }) : "";
    document.querySelectorAll("#viewer-thumbs [data-picture]").forEach(b => {
        const current = Number(b.dataset.picture) === viewer.index;
        b.setAttribute("aria-current", current);
        if (current) b.scrollIntoView({ block: "nearest", inline: "nearest" });
    });
}

// zoomable: the picture has a good deal more pixels than the screen shows of it
function checkZoomable() {
    const stage = document.getElementById("viewer-stage"), img = document.getElementById("viewer-img");
    if (stage.classList.contains("zoomed")) return;
    const zoomable = img.naturalWidth > img.clientWidth * 1.2 || img.naturalHeight > img.clientHeight * 1.2;
    stage.classList.toggle("zoomable", zoomable);
    document.getElementById("viewer-zoom").hidden = !zoomable;
    updateZoomButton();
}

// the magnifier with a plus (zoom in) or a minus (back)
function updateZoomButton() {
    const button = document.getElementById("viewer-zoom");
    const zoomed = document.getElementById("viewer-stage").classList.contains("zoomed");
    const sign = zoomed ? '<path d="M8 11h6"/>' : '<path d="M8 11h6"/><path d="M11 8v6"/>';
    button.innerHTML = icon("search", 20).replace("</svg>", `${sign}</svg>`);
    button.setAttribute("aria-label", t(zoomed ? "zoom_out" : "zoom_in"));
    button.title = t(zoomed ? "zoom_out" : "zoom_in");
}

// zoom in to the picture's own size, the point (x, y) of the screen staying where it was; or back
function setZoom(on, x, y) {
    const stage = document.getElementById("viewer-stage"), img = document.getElementById("viewer-img");
    if (!on) {
        stage.classList.remove("zoomed");
        img.style.width = img.style.height = "";
        updateZoomButton();
        return;
    }
    if (!stage.classList.contains("zoomable")) return;
    const box = img.getBoundingClientRect(), view = stage.getBoundingClientRect();
    x ??= view.left + view.width / 2;
    y ??= view.top + view.height / 2;
    const fx = Math.min(Math.max((x - box.left) / box.width, 0), 1);
    const fy = Math.min(Math.max((y - box.top) / box.height, 0), 1);
    stage.classList.add("zoomed");
    img.style.width = `${img.naturalWidth}px`;
    img.style.height = `${img.naturalHeight}px`;
    stage.scrollLeft = img.offsetLeft + fx * img.offsetWidth - (x - view.left);
    stage.scrollTop = img.offsetTop + fy * img.offsetHeight - (y - view.top);
    updateZoomButton();
}

function bindViewer() {
    const dialog = document.getElementById("viewer"), stage = document.getElementById("viewer-stage");
    const img = document.getElementById("viewer-img");
    const zoomed = () => stage.classList.contains("zoomed");
    document.getElementById("viewer-close").innerHTML = icon("x", 20);
    document.getElementById("viewer-prev").innerHTML = icon("left", 22);
    document.getElementById("viewer-next").innerHTML = icon("right", 22);

    document.addEventListener("click", event => {
        const el = event.target.closest("#game [data-view]");
        if (!el || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) return;
        event.preventDefault();
        openViewer(el);
    });
    document.getElementById("cover").addEventListener("keydown", event => {
        if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            openViewer(event.currentTarget);
        }
    });
    dialog.addEventListener("close", () => {
        img.removeAttribute("src");
        if (viewer.opener?.isConnected) viewer.opener.focus();
    });
    document.getElementById("viewer-close").onclick = () => dialog.close();
    document.getElementById("viewer-prev").onclick = () => showPicture(viewer.index - 1);
    document.getElementById("viewer-next").onclick = () => showPicture(viewer.index + 1);
    document.getElementById("viewer-zoom").onclick = () => setZoom(!zoomed());
    document.getElementById("viewer-thumbs").addEventListener("click", event => {
        const b = event.target.closest("[data-picture]");
        if (b) showPicture(Number(b.dataset.picture));
    });
    img.addEventListener("load", checkZoomable);
    window.addEventListener("resize", () => { if (dialog.open) checkZoomable(); });
    dialog.addEventListener("keydown", event => {
        if (viewer.list.length < 2) return;
        if (event.key === "ArrowLeft") showPicture(viewer.index - 1);
        else if (event.key === "ArrowRight") showPicture(viewer.index + 1);
        else return;
        event.preventDefault();
    });

    // a mouse drags a zoomed picture; a finger swipes to the next one (a zoomed one it scrolls, natively);
    // a click without a drag zooms in or out; a click on the dark around the picture closes
    let down = null;
    stage.addEventListener("pointerdown", event => {
        if (event.button !== 0) return;
        down = { x: event.clientX, y: event.clientY, left: stage.scrollLeft, top: stage.scrollTop, moved: false,
                 mouse: event.pointerType === "mouse" };
        if (down.mouse && zoomed()) {
            stage.setPointerCapture(event.pointerId);
            event.preventDefault();
        }
    });
    stage.addEventListener("pointermove", event => {
        if (!down) return;
        const dx = event.clientX - down.x, dy = event.clientY - down.y;
        if (Math.abs(dx) > 5 || Math.abs(dy) > 5) down.moved = true;
        if (down.mouse && down.moved && zoomed()) {
            stage.classList.add("dragging");
            stage.scrollLeft = down.left - dx;
            stage.scrollTop = down.top - dy;
        }
    });
    stage.addEventListener("pointerup", event => {
        if (!down) return;
        const start = down;
        down = null;
        stage.classList.remove("dragging");
        const dx = event.clientX - start.x, dy = event.clientY - start.y;
        if (!start.mouse && !zoomed() && viewer.list.length > 1 && Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) {
            showPicture(viewer.index + (dx < 0 ? 1 : -1));
            return;
        }
        if (start.moved) return;
        if (event.target === img) setZoom(!zoomed(), event.clientX, event.clientY);
        else if (!zoomed()) dialog.close();
    });
    stage.addEventListener("pointercancel", () => {
        down = null;
        stage.classList.remove("dragging");
    });
}

// IGDB's YouTube videos as thumbnails (i.ytimg.com); the player (youtube-nocookie) is only
// loaded on click, so opening the page doesn't load YouTube's player and its cookies
function renderVideos() {
    const videos = game.videos || [];
    document.getElementById("videos").classList.toggle("d-none", !videos.length);
    const player = document.getElementById("video-player");
    player.innerHTML = "";
    player.classList.add("d-none");

    const list = document.getElementById("video-list");
    list.innerHTML = videos.map(v => {
        const name = v.name || t("videos");
        return `<button type="button" class="video-thumb" data-video="${esc(v.id)}" title="${esc(name)}"
                    aria-label="${esc(t("play_video", { name }))}">
                <img src="https://i.ytimg.com/vi/${encodeURIComponent(v.id)}/mqdefault.jpg" alt="" loading="lazy" class="rounded">
                <span class="play" aria-hidden="true">▶</span>
                <span class="name">${esc(name)}</span></button>`;
    }).join("");
    list.querySelectorAll("[data-video]").forEach(btn => btn.onclick = () => {
        const id = encodeURIComponent(btn.dataset.video);
        player.innerHTML = `<iframe src="https://www.youtube-nocookie.com/embed/${id}?autoplay=1&rel=0"
            title="${esc(btn.title)}" allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
            allowfullscreen class="rounded"></iframe>`;
        player.classList.remove("d-none");
        player.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
}

// A store description about the game itself: the standard edition's, or a special edition's
// without its contents list ("Conteúdo da Collector's Edition: - ..." belongs to "O que inclui")
function aboutStoreText() {
    const standard = game.editions.find(e => e.name === "Standard");
    if (standard?.descriptions.length) return standard.descriptions[0];
    for (const d of game.editions.flatMap(e => e.descriptions)) {
        const text = withoutContents(d.text);
        if (text.length >= 150) return { ...d, text };
    }
    return null;
}

function withoutContents(text) {
    const lines = text.split("\n");
    const start = lines.findIndex(l => /conte[uú]do|inclui|includes|cont[eé]m/i.test(l));
    if (start < 0) return text;
    let end = start + 1;
    while (end < lines.length && /^\s*[-–•*·]/.test(lines[end])) end++;
    return [...lines.slice(0, start), ...lines.slice(end)].join("\n").trim();
}

// Long text shown on N lines with a "Ler mais" button
function clampedText(text, lines) {
    const long = text.length > lines * 90;
    const html = esc(text).replace(/\n/g, "<br>");
    return `<div class="clamped" style="--lines:${lines}">${html}</div>`
        + (long ? `<button type="button" class="btn btn-sm btn-secondary mt-1 clamp-toggle">${t("read_more")}</button>` : "");
}

function bindClampToggles(root) {
    root.querySelectorAll(".clamp-toggle").forEach(btn => btn.onclick = () => {
        const text = btn.previousElementSibling;
        const open = text.classList.toggle("open");
        btn.textContent = open ? t("read_less") : t("read_more");
    });
}

// "Conteúdo da Collector's Edition: - Estátua - Artbook ..." → ["Estátua", "Artbook", ...]
function editionContents(text) {
    const lines = text.split("\n");
    const start = lines.findIndex(l => /conte[uú]do|inclui|includes|cont[eé]m/i.test(l));
    if (start < 0) return [];
    const items = [];
    // items on the same line: "Conteúdo: - A - B - C"
    const sameLine = lines[start].split(/\s[-–•]\s/).slice(1);
    if (sameLine.length > 1) return sameLine.map(s => s.trim()).filter(Boolean);
    for (const line of lines.slice(start + 1)) {
        const m = line.match(/^\s*[-–•*·]\s*(.+)/);
        if (!m) { if (items.length) break; else continue; }
        items.push(m[1].trim());
    }
    if (items.length) return items;
    // a list without dashes ("Conteúdo Edição Deluxe:\nSteelbook\n3 veículos exclusivos:\n…"): the short
    // lines after it, until the store's prose starts again (a line of more than 6 words)
    for (const line of lines.slice(start + 1).map(l => l.trim())) {
        if (!line) continue;
        if (line.split(/\s+/).length > 6) break;
        items.push(line);
    }
    return items.length >= 2 ? items : [];
}

// What a special edition includes, from the store descriptions, with the stores' photos
function editionInfo(edition) {
    if (edition.name === "Standard" || (!edition.descriptions.length && !edition.photos.length)) return "";
    let text = "";
    if (edition.descriptions.length) {
        const withList = edition.descriptions.map(d => ({ ...d, items: editionContents(d.text) })).find(d => d.items.length);
        const source = withList || edition.descriptions[0];
        const body = withList
            ? `<ul class="mb-1">${withList.items.map(i => `<li>${esc(i)}</li>`).join("")}</ul>`
            : clampedText(source.text, 4);
        text = `${body}<div class="small text-body-secondary">${esc(t("according_to", { store: storeName(source.store) }))}</div>`;
    }
    return `
        <div class="edition-info">
            <h3 class="h6 mb-1">${t("whats_included")}${game.editions.length > 1 ? ` · ${esc(localName(edition))}` : ""}</h3>
            ${text}
            ${editionPhotos(edition.photos)}
        </div>`;
}

function editionPhotos(photos) {
    if (!photos.length) return "";
    const stores = [...new Set(photos.map(p => storeName(p.store)))].join(", ");
    return `
        <div class="screenshots mt-2">${photos.map(p => `
            <a href="${esc(p.url)}" data-view="${esc(p.url)}" target="_blank" rel="noopener">
                <img src="${esc(p.url)}" alt="${t("photo")}" loading="lazy"></a>`).join("")}</div>
        <div class="small text-body-secondary">${esc(t("photos_from", { store: stores }))}</div>`;
}

// An edition in the buy box: its stores, the lowest price ever, Tenho / Quero
function renderEdition(edition, i) {
    const panel = document.createElement("section");
    panel.id = `edition-${i}`;
    panel.dataset.editionIndex = i;
    const low = edition.lowest_price;
    panel.innerHTML = `
        <h2 class="visually-hidden">${esc(localName(edition))}</h2>
        ${edition.digital_code ? `<span class="badge text-bg-warning mb-2" title="${t("digital_code_hint")}">${icon("alert", 13)} ${t("digital_code")}</span>` : ""}
        ${offersTable(edition)}
        ${low ? `<div class="small text-body-secondary mt-2">${t("historical_low")} <strong class="text-body">${eur.format(low.price)}</strong>
            · ${fmtDate(low.date)} · ${esc(storeName(low.store))}</div>` : ""}
        <div class="d-flex flex-wrap gap-2 mt-3" data-collection="${edition.id}"></div>`;
    return panel;
}

// What the edition includes (special editions), beside the cover
function editionInfoPanel(edition, i) {
    const panel = document.createElement("div");
    panel.dataset.editionIndex = i;
    panel.innerHTML = editionInfo(edition);
    bindClampToggles(panel);
    return panel;
}

// The edition's price history, at the bottom of the page
function chartPanel(edition, i) {
    const panel = document.createElement("div");
    panel.dataset.editionIndex = i;
    panel.innerHTML = `
        <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
            <span class="small text-body-secondary">${t("new_copies")}</span>
            ${periodButtons()}
        </div>
        <div class="chart-box"><canvas id="chart-${i}" role="img"
            aria-label="${esc(t("price_history_of", { name: localName(edition) }))}"></canvas></div>
        <p class="small text-body-secondary mt-1 mb-0">${t("dashed_sold_out")}</p>
        <details class="mt-2">
            <summary class="small">${t("history_table")}</summary>
            ${historyTable(edition)}
        </details>`;
    return panel;
}

// The chart period (30 days … all time): the same for every chart on the page
function periodButtons() {
    const periods = [[30, "days_30"], [90, "days_90"], [365, "year_1"], [0, "all_time"]];
    return `<div class="btn-group btn-group-sm" role="group" aria-label="${esc(t("period"))}">${periods.map(([days, key]) => `
        <button type="button" class="btn ${days === rangeDays ? "btn-primary active" : "btn-secondary"}" data-days="${days}"
            aria-pressed="${days === rangeDays}">${t(key)}</button>`).join("")}</div>`;
}

// The edition's stores, cheapest in stock first: a row each (a green dot when in stock, the store,
// "Em stock" / "Esgotado" / "Pré-reserva", the price), the whole row opening the store's page
function offersTable(edition) {
    const rows = edition.offers.map(o => `
        <a href="${esc(o.url)}" target="_blank" rel="noopener" class="offer-row ${o.in_stock ? "" : "out"}"
           title="${esc(t("view_at", { store: storeName(o.store) }))}">
            <span class="dot" aria-hidden="true"></span>
            <span class="store">${esc(storeName(o.store))}${o.condition === "used" ? ` <span class="badge badge-soft ms-1">${t("used")}</span>` : ""}</span>
            <span class="stock">${o.is_preorder ? t("preorder") : o.in_stock ? t("in_stock") : t("sold_out")}</span>
            <span class="price">${o.was_price ? `<span class="was"><s class="text-body-secondary fw-normal small">${eur.format(o.was_price)}</s>
                <span class="badge text-bg-danger">-${o.discount_percent}%</span></span>` : ""}<span>${eur.format(o.price)}</span></span>
            <span class="go" aria-hidden="true">↗</span>
        </a>`).join("");
    return `<div class="offer-rows">${rows}</div>`;
}

function editionHistory(edition) {
    return history.filter(o => o.edition_id === edition.id && o.condition === "new");
}

function historyTable(edition) {
    const low = edition.lowest_price;
    const rows = editionHistory(edition)
        .flatMap(o => o.history.map(p => ({ ...p, store: o.store, offer_id: o.offer_id })))
        .sort((a, b) => b.date.localeCompare(a.date))
        .map(p => {
            const isLow = low && p.offer_id === low.offer_id && p.date === low.date;
            return `<tr class="${isLow ? "table-success" : ""}">
                <td>${fmtDateTime(p.date)}</td><td>${esc(storeName(p.store))}</td>
                <td class="text-end">${eur.format(p.price)}${isLow ? " ★" : ""}</td>
                <td>${p.in_stock ? t("in_stock") : t("sold_out")}</td></tr>`;
        }).join("");

    return `<table class="table table-sm mt-2 mb-0 prices">
        <thead><tr><th>${t("col_date")}</th><th>${t("col_store")}</th><th class="text-end">${t("col_price")}</th><th>${t("col_stock")}</th></tr></thead>
        <tbody>${rows || `<tr><td colspan="4" class="text-body-secondary">${t("no_history")}</td></tr>`}</tbody></table>`;
}

// The copies people sell for this game (render() runs again on theme changes: loaded once)
let marketLoaded = false, marketListings = [];
async function loadMarket() {
    document.getElementById("sell-link").href = `/sell?game_id=${GAME_ID}`;
    const wanted = document.getElementById("market-wanted");
    wanted.classList.toggle("d-none", !game.wanted_by);
    if (game.wanted_by) wanted.innerHTML = `<span class="badge text-bg-info">${t("in_demand")}</span> ${esc(t("in_demand_game", { n: game.wanted_by }))}`;
    if (marketLoaded) return;
    marketLoaded = true;
    const listings = marketListings = await fetch(`/api/listings?game_id=${GAME_ID}`).then(r => r.json()).catch(() => []);
    document.getElementById("market-listings").innerHTML = listings.map(l => listingCard(l)).join("");
    document.getElementById("market-empty").classList.toggle("d-none", listings.length > 0);
}

// Vertical crosshair under the cursor
const crosshair = {
    id: "crosshair",
    afterDatasetsDraw(chart) {
        const active = chart.tooltip?.getActiveElements?.() || [];
        if (!active.length) return;
        const x = active[0].element.x, { top, bottom } = chart.chartArea, ctx = chart.ctx;
        ctx.save();
        ctx.strokeStyle = css("--baseline");
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
        ctx.restore();
    },
};

const startOfDay = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());

function drawCharts() {
    charts.forEach(c => c.destroy());
    charts.length = 0;

    const now = new Date();
    const rangeStart = rangeDays ? new Date(now - rangeDays * 86400000) : null;

    game.editions.forEach((edition, i) => {
        const low = edition.lowest_price;
        const activeOffers = new Set(edition.offers.map(o => o.offer_id));
        const offers = editionHistory(edition);
        const allDates = offers.flatMap(o => o.history.map(p => new Date(p.date)));
        if (!allDates.length) return;

        const firstDate = new Date(Math.min(...allDates));
        const xMin = startOfDay(rangeStart && rangeStart > firstDate ? rangeStart : firstDate);
        const days = [];
        for (let d = xMin; d <= now; d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) days.push(d);

        // One point a day per store (prices are only saved when they change): that day's last price,
        // so hovering any day shows every store's price then; a dot where it changed that day
        const datasets = offers.map(o => {
            const color = storeColor(o.store);
            const changes = o.history.map(p => ({ at: new Date(p.date), y: p.price, in_stock: p.in_stock, date: p.date }));
            const end = activeOffers.has(o.offer_id) ? now : changes[changes.length - 1].at;   // gone from the store: stops
            let next = 0, current = null;
            const points = days.map(day => {
                const dayEnd = new Date(day.getFullYear(), day.getMonth(), day.getDate() + 1);
                let changed = false;
                while (next < changes.length && changes[next].at < dayEnd) { current = changes[next++]; changed = true; }
                if (!current || day > end) return { x: day, y: null };
                return { x: day, y: current.y, in_stock: current.in_stock, date: current.date, changed };
            });

            const isLow = p => low && o.offer_id === low.offer_id && p.changed && p.date === low.date;
            return {
                label: storeName(o.store),
                data: points,
                stepped: true,
                spanGaps: false,
                borderColor: color,
                backgroundColor: color,
                borderWidth: 2,
                borderCapStyle: "round",
                borderJoinStyle: "round",
                segment: { borderDash: ctx => ctx.p0.raw.in_stock ? undefined : [4, 4] },
                pointRadius: ctx => isLow(ctx.raw) ? 6 : ctx.raw.changed ? 3 : 0,
                pointHoverRadius: 5,
                pointBorderColor: css("--surface-1"),
                pointBorderWidth: ctx => isLow(ctx.raw) ? 2 : 1,
                pointHitRadius: 8,
            };
        });

        const annotations = low ? {
            lowLine: {
                type: "line",
                yMin: low.price, yMax: low.price,
                borderColor: css("--text-secondary"),
                borderWidth: 1,
                label: {
                    display: true,
                    content: t("chart_low", { price: eur.format(low.price) }),
                    position: "start",
                    color: css("--text-primary"),
                    backgroundColor: css("--surface-1"),
                    font: { size: 11, weight: "600" },
                    padding: 3,
                    yAdjust: -10,
                },
            },
        } : {};

        Chart.defaults.font.family = 'system-ui, -apple-system, "Segoe UI", sans-serif';
        charts.push(new Chart(document.getElementById(`chart-${i}`), {
            type: "line",
            data: { datasets },
            plugins: [crosshair],
            options: {
                maintainAspectRatio: false,
                animation: false,
                // every store's price on the hovered day (the points share their days)
                interaction: { mode: "index", intersect: false },
                scales: {
                    x: {
                        type: "time",
                        min: xMin, max: days[days.length - 1],
                        time: { minUnit: "day", tooltipFormat: "dd/MM/yyyy", displayFormats: { day: "dd/MM", week: "dd/MM", month: "MM/yyyy" } },
                        grid: { color: css("--gridline") },
                        border: { color: css("--baseline") },
                        ticks: { color: css("--text-muted"), maxTicksLimit: 8 },
                    },
                    y: {
                        grace: "10%",
                        grid: { color: css("--gridline") },
                        border: { display: false },
                        ticks: { color: css("--text-muted"), callback: v => eur.format(v) },
                    },
                },
                plugins: {
                    legend: {
                        display: datasets.length > 1,
                        align: "start",
                        labels: { color: css("--text-secondary"), boxWidth: 16, boxHeight: 3 },
                    },
                    tooltip: {
                        filter: item => item.raw.y != null,     // a store with no price that day
                        callbacks: {
                            label: ctx => {
                                const p = ctx.raw;
                                return `${ctx.dataset.label}: ${eur.format(p.y)}${p.in_stock ? "" : ` ${t("chart_sold_out")}`}${p.changed ? ` ${t("chart_changed")}` : ""}`;
                            },
                        },
                    },
                    annotation: { annotations },
                },
            },
        }));
    });
}

// Period buttons (one group per chart, one setting): the selected one solid blue, the others grey
document.addEventListener("click", e => {
    const btn = e.target.closest("[data-days]");
    if (!btn) return;
    rangeDays = Number(btn.dataset.days);
    document.querySelectorAll("[data-days]").forEach(b => {
        const selected = Number(b.dataset.days) === rangeDays;
        b.classList.toggle("active", selected);
        b.classList.toggle("btn-primary", selected);
        b.classList.toggle("btn-secondary", !selected);
        b.setAttribute("aria-pressed", selected);
    });
    drawCharts();
});

// toggleDark(): static/common.js. The charts read their colours from CSS, so redraw them
function onThemeChange() {
    if (game) render();
}

// Back to the search or front page tab this game was opened from (remembered by the
// search page for this browser tab); works after reloads and doesn't rely on browser history
function setBackLink() {
    const last = saved("lastListPage", null, "sessionStorage");
    if (!last || !last.startsWith("/browse?")) return;   // only our own pages
    const link = document.getElementById("back-link");
    link.href = last;
    if (new URLSearchParams(last.split("?")[1]).get("q")) link.textContent = t("back_search");
}

// --- the user's collection: "Tenho" / "Quero" per edition (app/services/collection_service.py) ---
const accountReady = renderAccountArea();
let collectionIds = null;      // {edition_id: {owned?: item id, wishlist?: item id, target?: price}}, loaded once

async function fillCollectionButtons() {
    await accountReady;
    if (currentUser && collectionIds === null) {
        collectionIds = await fetch("/api/collection/editions").then(r => r.ok ? r.json() : {}).catch(() => ({}));
    }
    document.querySelectorAll("[data-collection]").forEach(box => {
        const mine = (collectionIds || {})[box.dataset.collection] || {};
        box.innerHTML = ["owned", "wishlist"].map(kind => `
            <button type="button" class="btn btn-sm ${mine[kind] ? "btn-primary" : "btn-secondary"}" data-kind="${kind}"
                    aria-pressed="${!!mine[kind]}">${t(mine[kind] ? `collection_in_${kind}` : `collection_add_${kind}`)}</button>`).join("")
            + (mine.wishlist ? `<button type="button" class="btn btn-sm btn-secondary" data-target aria-haspopup="dialog">${icon("bell", 14)}
                ${esc(mine.target ? t("target_badge", { price: eur.format(mine.target) }) : t("target_title"))}</button>` : "")
            + (mine.owned || mine.wishlist ? `<a href="${mine.owned ? "/collection" : "/wishlist"}" class="btn btn-sm btn-link">${t("collection_open")}</a>` : "");
        box.querySelectorAll("[data-kind]").forEach(b => b.onclick = () => toggleCollection(Number(box.dataset.collection), b.dataset.kind));
        box.querySelector("[data-target]")?.addEventListener("click", () => openTarget(Number(box.dataset.collection)));
    });
}

// A wish's target price from here too (user, 2026-10-19), in the wishlist page's window (market.js targetForm)
function openTarget(editionId) {
    const edition = game.editions.find(e => e.id === editionId);
    const mine = collectionIds[editionId];
    const prices = [...edition.offers.filter(o => o.in_stock && o.condition === "new").map(o => o.price),
                    ...marketListings.filter(l => l.edition_id === editionId && l.status === "active").map(l => l.price)];
    const dialog = document.getElementById("target-dialog"), body = document.getElementById("target-dialog-body");
    dialog.onclick = event => { if (event.target === dialog) dialog.close(); };      // a click outside the window
    const name = localName(game, "title") + (game.editions.length > 1 ? ` (${localName(edition)})` : "");
    const cover = game.cover_image_id ? igdbImage(game.cover_image_id, "t_cover_small") : document.getElementById("cover")?.src;
    body.innerHTML = targetForm({ image: cover, name,
                                  platform: game.platform_name, now: prices.length ? Math.min(...prices) : null, target: mine.target });
    bindTargetForm(dialog, body, mine.wishlist, async () => {
        collectionIds = await fetch("/api/collection/editions").then(r => r.json());
        await fillCollectionButtons();
        document.querySelector(`[data-collection="${editionId}"] [data-target]`)?.focus();
    });
}

async function toggleCollection(editionId, kind) {
    if (!currentUser) return location.assign(`/account?next=${encodeURIComponent(location.pathname)}`);
    const mine = collectionIds[editionId] || {};
    const { ok, data } = mine[kind]
        ? await api(`/api/collection/${mine[kind]}`, { method: "DELETE" })
        : await api("/api/collection", { body: { edition_id: editionId, kind } });
    if (!ok) return;
    collectionIds = await fetch("/api/collection/editions").then(r => r.json());   // "owned" also clears the wish
    fillCollectionButtons();
}

// --- players' reviews (app/services/review_service.py) ---
let reviewPage = null;          // the API's answer: {summary, mine, reviews, page, pages}
let reviewsLoaded = false, editingReview = false;

// render() runs again on theme changes: load once, and don't redraw a form being written
async function loadReviewsOnce() {
    if (reviewsLoaded) return;
    reviewsLoaded = true;
    document.getElementById("reviews-more").onclick = () => loadReviews(reviewPage.page + 1);
    await accountReady;
    loadReviews(1);
}

async function loadReviews(page) {
    const data = await fetch(`/api/games/${GAME_ID}/reviews?page=${page}`).then(r => r.ok ? r.json() : null).catch(() => null);
    if (!data) return;
    if (page > 1) data.reviews = reviewPage.reviews.concat(data.reviews);
    showReviews(data);
}

function showReviews(data) {
    reviewPage = data;
    const { summary, reviews, page, pages } = data;
    document.getElementById("reviews-platform").textContent = t("reviews_platform", { platform: game.platform_name });
    const most = Math.max(1, ...summary.distribution);
    const bar = (score, n) => `
        <div class="d-flex align-items-center gap-2">
            <span class="small text-end" style="width: 1.25rem;">${score}</span>
            <div class="progress flex-fill" style="height: .5rem;" role="progressbar" aria-valuemin="0"
                 aria-valuemax="${summary.count}" aria-valuenow="${n}" aria-label="${esc(t("reviews_bar", { score, count: n }))}">
                <div class="progress-bar" style="width: ${100 * n / most}%"></div></div>
            <span class="small text-body-secondary" style="width: 1.5rem;">${n}</span>
        </div>`;
    document.getElementById("reviews-summary").innerHTML = summary.count ? `
        <div class="text-center">
            <div class="display-6 fw-semibold">${fmtNumber(summary.average)}<span class="fs-6 text-body-secondary">/10</span></div>
            <div class="small text-body-secondary">${esc(summary.count === 1 ? t("reviews_count_one") : t("reviews_count", { count: summary.count }))}</div>
        </div>
        <div class="review-bars flex-fill">${summary.distribution.map((n, i) => bar(i + 1, n)).reverse().join("")}</div>`
        : `<p class="small text-body-secondary mb-0">${esc(t("reviews_none"))}</p>`;
    renderMyReview();
    const list = document.getElementById("reviews-list");
    list.innerHTML = reviews.filter(r => !r.mine).map(reviewItem).join("");
    bindClampToggles(list);
    document.getElementById("reviews-more").classList.toggle("d-none", page >= pages);
}

function scoreBadge(score) {
    const style = score >= 8 ? "text-bg-success" : score >= 5 ? "text-bg-warning" : "text-bg-danger";
    return `<span class="badge ${style} fs-6">${score}/10</span>`;
}

function reviewItem(r) {
    return `<article class="border-top pt-3">
        <div class="d-flex flex-wrap align-items-center gap-2 mb-1">${scoreBadge(r.score)}
            ${r.title ? `<strong>${esc(r.title)}</strong>` : ""}</div>
        ${r.body ? clampedText(r.body, 5) : ""}
        <div class="small text-body-secondary mt-1">
            ${userLink(r.username)}
            ${r.owner ? `<span class="badge bg-body-secondary text-body border" title="${esc(t("review_owner_hint"))}">${icon("library", 13)} ${esc(t("review_owner"))}</span>` : ""}
            · ${fmtDate(r.created_at)}${r.edited ? ` (${esc(t("review_edited"))})` : ""}
            ${r.mine ? "" : `· ${reportButton("review", r.id)}`}
        </div>
    </article>`;
}

// The user's own review (with Edit / Delete), the form, or a link to log in
function renderMyReview() {
    const box = document.getElementById("review-mine");
    const mine = reviewPage.mine;
    if (!currentUser) {
        box.innerHTML = `<a href="/account?next=${encodeURIComponent(location.pathname)}" class="small">${esc(t("reviews_login"))}</a>`;
    } else if (editingReview) {
        box.innerHTML = reviewForm(mine);
        const form = box.querySelector("form");
        form.querySelector("[value=cancel]").onclick = () => { editingReview = false; renderMyReview(); };
        form.onsubmit = e => { e.preventDefault(); saveReview(form); };
    } else if (mine) {
        box.innerHTML = `<h3 class="h6">${esc(t("review_yours"))}</h3>
            ${mine.hidden ? `<div class="alert alert-warning py-1 px-2 small mb-2">${esc(t("review_hidden"))}</div>` : ""}
            ${reviewItem({ ...mine, mine: true })}
            ${mine.hidden ? "" : `<div class="d-flex gap-2 mt-2">
                <button type="button" class="btn btn-sm btn-primary" data-review="edit">${esc(t("review_edit"))}</button>
                <button type="button" class="btn btn-sm btn-danger" data-review="delete">${esc(t("review_delete"))}</button>
            </div>`}`;
        bindClampToggles(box);
        box.querySelector("[data-review=edit]")?.addEventListener("click", () => { editingReview = true; renderMyReview(); });
        box.querySelector("[data-review=delete]")?.addEventListener("click", deleteReview);
    } else {
        box.innerHTML = `<button type="button" class="btn btn-sm btn-primary">${esc(t("review_write"))}</button>`;
        box.querySelector("button").onclick = () => { editingReview = true; renderMyReview(); };
    }
}

function reviewForm(mine) {
    const scores = Array.from({ length: 10 }, (_, i) => i + 1).map(n => `
        <input type="radio" class="btn-check" name="score" id="score-${n}" value="${n}" required ${mine?.score === n ? "checked" : ""}>
        <label class="btn btn-sm btn-secondary" for="score-${n}">${n}</label>`).join("");
    return `<form class="border rounded p-2 p-sm-3">
        <fieldset class="mb-2">
            <legend class="form-label small mb-1">${esc(t("review_score"))}</legend>
            <div class="review-scores">${scores}</div>
        </fieldset>
        <label for="review-title" class="form-label small">${esc(t("review_title_label"))}</label>
        <input id="review-title" name="title" maxlength="120" class="form-control form-control-sm mb-2" value="${esc(mine?.title || "")}">
        <label for="review-body" class="form-label small">${esc(t("review_body_label"))}</label>
        <textarea id="review-body" name="body" maxlength="4000" rows="4" class="form-control form-control-sm mb-2">${esc(mine?.body || "")}</textarea>
        <div class="alert d-none py-1 px-2 small" role="alert"></div>
        <div class="d-flex justify-content-end gap-2">
            <button type="button" value="cancel" class="btn btn-sm btn-secondary">${esc(t("cancel"))}</button>
            <button type="submit" class="btn btn-sm btn-primary">${esc(t("review_save"))}</button>
        </div>
    </form>`;
}

async function saveReview(form) {
    const fields = form.elements;     // form.title would be the form's own title attribute
    const { ok, data } = await api(`/api/games/${GAME_ID}/reviews/mine`, { method: "PUT",
        body: { score: Number(fields.score.value), title: fields.title.value, body: fields.body.value } });
    if (!ok) {
        const message = form.querySelector(".alert");
        message.className = "alert alert-warning py-1 px-2 small";
        message.textContent = t(`error_${data?.error || "unknown"}`);
        return;
    }
    editingReview = false;
    showReviews(data);
}

async function deleteReview() {
    if (!confirm(t("review_delete_confirm"))) return;
    const { ok, data } = await api(`/api/games/${GAME_ID}/reviews/mine`, { method: "DELETE" });
    if (ok) showReviews(data);
}

applyI18n();
setBackLink();   // after applyI18n, which sets the default "← Voltar"
bindViewer();
load();
