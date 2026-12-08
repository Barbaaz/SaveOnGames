// The collection page (templates/collection.html). A file, not inline: the site's CSP only runs scripts from files.
const STATUSES = ["finished", "playing", "backlog", "paused", "dropped", "owned"];
let data = null;
// which page: /collection (owned) or /wishlist (user, 2026-10-13: two pages, not two tabs)
const kind = document.body.dataset.kind === "wishlist" ? "wishlist" : "owned";
document.getElementById("alerts-icon").innerHTML = icon("bell", 20);

function showMessage(ok, text) {
    const box = document.getElementById("message");
    box.className = `alert ${ok ? "alert-success" : "alert-warning"} py-2 small`;
    box.textContent = text;
}

// A figure: its label, the value, one line under it, and for a share a meter (the dataviz skill's stat tile)
function stat(label, value, sub = "", share = null) {
    return `<div class="stat-tile">
        <div class="stat-label">${esc(label)}</div>
        <div class="stat-value">${value}</div>
        ${share === null ? "" : `<div class="stat-meter" role="img" aria-label="${Math.round(share)}%"><span style="width: ${Math.min(100, share)}%"></span></div>`}
        ${sub ? `<div class="stat-sub">${sub}</div>` : ""}
    </div>`;
}

// A part-to-whole bar and its legend (the counts always shown: some colours are pale on white). A legend
// button filters the grid by that status / platform (the sidebar's box)
function stackBar(title, parts, group) {
    const total = parts.reduce((n, p) => n + p.n, 0);
    if (!total) return "";
    const share = n => `${fmtNumber(Math.round(1000 * n / total) / 10)}%`;
    return `<div class="col-md-6">
        <div class="stack-title">${esc(title)}</div>
        <div class="stack-bar" role="img" aria-label="${esc(parts.map(p => `${p.label}: ${p.n}`).join(", "))}">
            ${parts.map(p => `<span style="flex: ${p.n} 1 0; background: ${p.color};" title="${esc(`${p.label}: ${fmtNumber(p.n)} (${share(p.n)})`)}"></span>`).join("")}
        </div>
        <ul class="stack-legend">${parts.map(p => `<li>
            ${p.value === null ? `<span class="d-inline-flex align-items-center gap-1 small px-1">` : `<button type="button" data-stat-filter="${group}" data-value="${esc(p.value)}"
                aria-pressed="${!!chosen.owned[group]?.has(p.value) && chosen.owned[group].size === 1}">`}
                <span class="swatch" style="background: ${p.color};"></span>${esc(p.label)} <span class="count">${fmtNumber(p.n)}</span>
            ${p.value === null ? "</span>" : "</button>"}</li>`).join("")}</ul>
    </div>`;
}

// The order of the status bar (blue and violet never side by side: checked), "Na coleção" last, in grey
const STATUS_BAR = ["finished", "playing", "paused", "backlog", "dropped", "owned"];
const MAX_PLATFORM_SLOTS = 5;

// Only the figures there is something to show for (an empty collection shows the two counts)
function renderStats() {
    if (kind !== "owned") return document.getElementById("stats").classList.add("d-none");   // the owned games' figures
    const s = data.stats;
    const owned = data.items.filter(i => i.kind === "owned");
    const played = owned.filter(i => i.hours).length;
    const pct = (n, of) => of ? Math.round(100 * n / of) : 0;
    const tiles = [
        stat(t("collection_owned_count"), fmtNumber(s.owned), esc(t("collection_stat_wishes", { n: fmtNumber(s.wishlist) }))),
        s.owned && stat(t("collection_completed"), fmtNumber(s.completed),
                        esc(t("collection_stat_of_collection", { pct: pct(s.completed, s.owned) })), pct(s.completed, s.owned)),
        s.hours && stat(t("collection_hours"), `${fmtNumber(Math.round(s.hours))} h`,
                        esc(t("collection_stat_hours_in", { n: fmtNumber(played) }))),
        s.achievements_total && stat(t("collection_achievements"), fmtNumber(s.achievements),
                        esc(t("collection_stat_of_total", { total: fmtNumber(s.achievements_total), pct: pct(s.achievements, s.achievements_total) })),
                        100 * s.achievements / s.achievements_total),
        s.priced_new && stat(t("collection_worth_new"), eur.format(s.worth_new), esc(t("collection_stat_priced", { n: fmtNumber(s.priced_new) }))),
        s.priced_used && stat(t("collection_worth_used"), eur.format(s.worth_used), esc(t("collection_stat_priced_used", { n: fmtNumber(s.priced_used) }))),
    ].filter(Boolean).join("");
    const statuses = STATUS_BAR.filter(x => s.statuses[x]).map(x => ({
        value: x, label: t(`status_play_${x}`), n: s.statuses[x], color: `var(--status-${x === "owned" ? "none" : x})` }));
    const top = s.platforms.slice(0, MAX_PLATFORM_SLOTS), rest = s.platforms.slice(MAX_PLATFORM_SLOTS);
    const platforms = top.map(([name, n], i) => ({ value: name, label: name, n, color: `var(--series-${i + 1})` }));
    if (rest.length) platforms.push({ value: null, label: t("collection_stat_other_platforms", { n: rest.length }),
                                      n: rest.reduce((sum, [, n]) => sum + n, 0), color: "var(--series-other)" });
    const bars = stackBar(t("collection_stat_by_status"), statuses, "status") + stackBar(t("collection_stat_by_platform"), platforms, "platform");
    const box = document.getElementById("stats");
    box.innerHTML = `<div class="stat-row">${tiles}</div>${bars ? `<div class="row g-3 mt-1">${bars}</div>` : ""}`;
    box.querySelectorAll("[data-stat-filter]").forEach(b => b.onclick = () => {
        const group = b.dataset.statFilter, only = b.getAttribute("aria-pressed") !== "true";
        chosen.owned[group] = new Set(only ? [b.dataset.value] : []);    // that one alone, or none again
        renderItems();
        renderStats();
        document.getElementById("items").scrollIntoView({ behavior: "smooth", block: "start" });
    });
}

// What it costs now, one fact per line so the cards line up: best store price and store, else "Ver na
// Steam", "À procura" or no price; the cheapest used copy; a wish's badges (on sale, lowest, cheaper)
function priceLine(item) {
    const parts = [];
    if (item.best_price !== null) {
        parts.push(`<span title="${esc(t("collection_best_now"))}"><strong>${eur.format(item.best_price)}</strong> · ${esc(item.best_store)}</span>`);
    } else if (item.steam_app_id) {
        // no store here sells it, but it's on Steam (a PC game; user, 2026-10-11)
        // a button (user, 2026-10-12), without padding top and bottom: it keeps to the card's one line
        parts.push(`<a class="btn btn-sm btn-secondary py-0 px-2" href="https://store.steampowered.com/app/${Number(item.steam_app_id)}/"
                       target="_blank" rel="noopener">${t("collection_on_steam")}</a>`);
    } else if (item.kind === "wishlist" && !item.used) {
        // nobody sells it: "looking for", with an e-mail when a store or a user does (wish_alert_service)
        parts.push(`<span class="badge text-bg-info" title="${esc(t("collection_looking_for_help"))}">${t("collection_looking_for")}</span>`);
    } else {
        parts.push(`<span class="text-body-secondary">${t("collection_no_store_price")}</span>`);
    }
    const used = item.used ? `<a href="/listing/${item.used.listing_id}">${esc(t("used_from", { price: eur.format(item.used.price) }))}</a>` : "";
    // a wish not out yet: its release date where a used copy would be (nobody sells a used copy of it)
    const second = item.kind === "wishlist" && item.is_preorder && !used
        ? `<span class="text-body-secondary">${icon("calendar", 13)} ${esc(releaseLabel(item.release_date, item.date_is_estimate))}</span>` : used;
    const lines = `<div class="item-line small">${parts.join("")}</div><div class="item-line small">${second}</div>`;
    if (item.kind !== "wishlist") return lines;
    const badges = [
        item.on_sale ? `<span class="badge text-bg-danger">${t("tag_on_sale")}${item.discount ? ` −${Math.round(item.discount)}%` : ""}</span>` : "",
        item.at_historical_low ? `<span class="badge text-bg-success">${t("low_badge")}</span>` : "",
        item.price_drop ? `<span class="badge text-bg-warning" title="${esc(t("collection_wished_at", { price: eur.format(item.wish_price) }))}">${t("collection_price_drop", { amount: eur.format(item.price_drop) })}</span>` : "",
        // the price the user waits for (user, 2026-10-16): green once the best new or used price gets there
        item.target_price ? `<span class="badge ${item.target_hit ? "text-bg-success" : "text-bg-secondary"}">${esc(t(item.target_hit
            ? "target_hit_badge" : "target_badge", { price: eur.format(item.target_price) }))}</span>` : "",
    ].join("");
    return lines + `<div class="item-facts small">${badges}</div>`;
}

// What the user wrote about an owned game, in fixed rows (collection_grid.js factRows); the notes are in the
// editor ("Editar")
function ownedFacts(item) {
    return factRows(item);
}

// The edit window's controls (user, 2026-10-12: "more intuitive"): the status and the format as buttons
// (the status in its badge's colour), the progress together (hours, trophies with a bar, the platinum),
// the score as 1-10 buttons, the notes. Each is saved as it changes ("✓ Guardado")
function choices(field, options, current, label) {
    return `<div class="choice-group" role="group" aria-label="${esc(label)}">${options.map(o => `
        <button type="button" class="choice" data-choice="${field}" data-value="${esc(o.value)}" data-on="${o.css || "choice-on"}"
                aria-pressed="${o.value === current}">${o.label}</button>`).join("")}</div>`;
}

function section(title, content) {
    return `<section class="editor-section"><h3 class="editor-title">${esc(title)}</h3>${content}</section>`;
}

function progressBar(item) {
    if (!item.achievements_total) return "";
    const share = Math.min(100, Math.round(100 * (item.achievements || 0) / item.achievements_total));
    return `<div class="d-flex align-items-center gap-2 mt-2"><div class="progress flex-grow-1" style="height: .5rem;" role="progressbar"
                 aria-valuenow="${share}" aria-valuemin="0" aria-valuemax="100"><div class="progress-bar" style="width: ${share}%"></div></div>
            <span class="small text-body-secondary">${share}%</span></div>`;
}

function ownedControls(item) {
    const playstation = (item.platform_name || "").startsWith("PlayStation");
    const statuses = STATUSES.map(s => ({ value: s, css: STATUS_LOOK[s].css,
                                          label: `${STATUS_LOOK[s].icon ? `${icon(STATUS_LOOK[s].icon, 14)} ` : ""}${esc(t(`status_play_${s}`))}` }));
    return `
        ${section(t("collection_status"), choices("status", statuses, item.status || "owned", t("collection_status")))}
        ${section(t("collection_format"), choices("format", ["physical", "digital"].map(f => ({ value: f, label: esc(t(`format_${f}`)) })),
                                                  item.format || "physical", t("collection_format")))}
        ${section(t("collection_progress"), `
            <div class="row g-2">
                <div class="col-5"><label class="small text-body-secondary d-block" for="edit-hours">${esc(t("collection_hours"))}</label>
                    <div class="input-group input-group-sm">
                        <input id="edit-hours" type="text" inputmode="decimal" class="form-control" data-field="hours"
                               value="${item.hours === null ? "" : fmtNumber(item.hours)}" placeholder="0"><span class="input-group-text">h</span></div></div>
                <div class="col-7"><span class="small text-body-secondary d-block">${esc(t("collection_trophies"))}</span>
                    <div class="input-group input-group-sm">
                        <input type="number" min="0" class="form-control" data-field="achievements" value="${item.achievements ?? ""}" placeholder="0"
                               aria-label="${esc(t("collection_achievements_done"))}">
                        <span class="input-group-text">/</span>
                        <input type="number" min="0" class="form-control" data-field="achievements_total" value="${item.achievements_total ?? ""}"
                               placeholder="—" aria-label="${esc(t("collection_achievements_total"))}"></div></div>
            </div>
            <div data-progress>${progressBar(item)}</div>
            ${playstation ? `<button type="button" class="choice mt-2" data-toggle="platinum" data-on="cover-platinum"
                                     aria-pressed="${!!item.platinum}">${icon("trophy", 14)} ${esc(t("collection_platinum"))}</button>` : ""}`)}
        ${section(t("collection_your_score"), `
            ${choices("score", [{ value: "", label: "—" }, ...Array.from({ length: 10 }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }))],
                      item.score ? String(item.score) : "", t("collection_your_score"))}
            <div class="small text-body-secondary mt-1">${esc(t(item.score_locked ? "collection_score_locked" : "collection_score_hint"))}</div>`)}
        ${item.kind === "owned" ? section(t("collection_dlc"), `<div data-dlc class="small text-body-secondary">${esc(t("dlc_loading"))}</div>`) : ""}
        ${section(t("collection_notes"), `
            <textarea class="form-control form-control-sm" rows="2" maxlength="1000" data-field="notes"
                      aria-label="${esc(t("collection_notes"))}">${esc(item.notes || "")}</textarea>`)}`;
}

// One item as a card in the grid: cover, name, platform, prices, what the user wrote, buttons
function itemRow(item) {
    const owned = item.kind === "owned";
    return `
        <div class="col">
          <div class="card h-100 item-card overflow-hidden ${item.good_deal ? "border-success border-2" : ""}" data-id="${item.id}">
            <div class="position-relative">
                <a href="/game/${item.game_id}" class="item-cover-link" tabindex="-1" aria-hidden="true"><img class="item-cover ${coverClass(item.image)}" src="${esc(item.image || "")}" alt="" loading="lazy"></a>
                ${owned ? coverBadges(item) : item.is_preorder
                    ? `<div class="cover-badges"><span class="badge badge-pre">${esc(t("preorder"))}</span></div>` : ""}
            </div>
            <div class="card-body p-2 d-flex flex-column min-w-0">
                    <a href="/game/${item.game_id}" class="item-title fw-semibold small link-body-emphasis text-decoration-none">${esc(localName(item) || "")}</a>
                    <div class="item-line small text-body-secondary">${esc(item.platform_name || "")}</div>
                    <div class="mt-1">${priceLine(item)}</div>
                    ${owned ? `<div class="mt-1" data-facts>${ownedFacts(item)}</div>` : ""}
                    <div class="item-actions mt-auto pt-2">
                        ${owned ? `<button type="button" class="btn btn-sm btn-secondary" data-action="edit" aria-haspopup="dialog">${t("collection_edit")}</button>` : ""}
                        ${owned
                            // only physical copies can be sold (a digital game can't be handed over)
                            ? (item.format === "digital" ? "" : `<a class="btn btn-sm btn-success" href="/sell?game_id=${item.game_id}&edition_id=${item.edition_id}">${t("collection_sell")}</a>`)
                            : `<button type="button" class="btn btn-sm btn-success" data-action="bought">${t("collection_bought")}</button>
                               <button type="button" class="btn btn-sm btn-secondary" data-action="target" aria-haspopup="dialog"
                                       aria-label="${esc(t("target_title"))}" title="${esc(t("target_title"))}">${icon("bell", 14)}</button>`}
                        <button type="button" class="btn btn-sm btn-danger ms-auto" data-action="remove"
                                aria-label="${esc(t("collection_remove"))}" title="${esc(t("collection_remove"))}">✕</button>
                    </div>
            </div>
          </div>
        </div>`;
}

// The sidebar's ticked boxes, one set per tab (collection_grid.js)
const chosen = { owned: {}, wishlist: {} };
function filterGroups(items) {
    if (kind === "owned") return ownedFilterGroups(items);
    return [platformGroup(items),
            { key: "show", title: t("collection_wish_filter"), options: Object.keys(WISH_FILTERS).filter(Boolean)
                  .map(f => ({ value: f, label: t(`wish_filter_${f}`) })), test: (i, v) => WISH_FILTERS[v](i) }];
}

// The order and, on the wishlist, which wishes (user, 2026-10-11: "sort my wishlist and maybe filter it")
// the wishlist also by the discount and the sale price (user, 2026-10-12)
const SORTS = { owned: ["name", "added", "value", "hours"],
                wishlist: ["name", "added", "price_asc", "price_desc", "discount", "sale_price", "drop"] };
const WISH_FILTERS = {
    "": () => true,
    deals: i => i.good_deal,                                     // on sale, at its lowest, or cheaper than when wished
    available: i => i.best_price !== null || !!i.used || !!i.steam_app_id,
    used: i => !!i.used,
    looking: i => i.best_price === null && !i.used && !i.steam_app_id,   // nobody sells it ("À procura")
};
const sortBy = { owned: "name", wishlist: "name" };
const price = i => i.best_price ?? i.used?.price ?? null;
const last = (a, b, value, descending) => {                       // no value: at the end, either way
    const x = value(a), y = value(b);
    if (x === null || y === null) return (x === null) - (y === null);
    return descending ? y - x : x - y;
};
const byName = (a, b) => (localName(a) || "").localeCompare(localName(b) || "", LOCALE);
const ORDER = {
    name: byName,
    added: (a, b) => (b.created_at || "").localeCompare(a.created_at || ""),
    value: (a, b) => last(a, b, price, true),
    hours: (a, b) => last(a, b, i => i.hours ?? null, true),
    price_asc: (a, b) => last(a, b, price, false),
    price_desc: (a, b) => last(a, b, price, true),
    drop: (a, b) => last(a, b, i => i.price_drop ?? null, true),
    discount: (a, b) => last(a, b, i => i.discount ?? null, true),          // not on sale: at the end
    sale_price: (a, b) => last(a, b, i => i.sale_price ?? null, false),
};

function sortOptions() {
    const sort = document.getElementById("sort");
    sort.innerHTML = SORTS[kind].map(s => `<option value="${s}" ${sortBy[kind] === s ? "selected" : ""}>${t(`sort_${s}`)}</option>`).join("");
}

function renderItems() {
    const addTitle = t(kind === "owned" ? "collection_add_game_owned" : "collection_add_game_wish");
    document.getElementById("add-game-title").textContent = addTitle;
    document.getElementById("open-add").innerHTML = `${icon("plus", 16)} ${esc(addTitle)}`;
    sortOptions();
    const words = document.getElementById("filter-text").value.toLowerCase().split(/\s+/).filter(Boolean);
    const listed = data.items.filter(i => i.kind === kind
        && words.every(w => `${i.name || ""} ${i.name_en || ""}`.toLowerCase().includes(w)));
    const groups = filterGroups(listed);
    const sidebar = document.getElementById("filters");
    renderFilters(sidebar, listed, groups, chosen[kind], renderItems);
    filtersToggle(document.getElementById("filters-toggle"), sidebar, chosen[kind]);
    const items = filterItems(listed, groups, chosen[kind]).sort((a, b) => ORDER[sortBy[kind]](a, b) || byName(a, b));
    const list = document.getElementById("items");
    list.innerHTML = items.map(itemRow).join("");
    const empty = document.getElementById("empty");
    empty.textContent = data.items.some(i => i.kind === kind) ? t("no_results") : t(`collection_empty_${kind}`);
    empty.classList.toggle("d-none", items.length > 0);

    list.querySelectorAll("[data-id]").forEach(row => {
        const id = row.dataset.id;
        const editButton = row.querySelector("[data-action=edit]");
        if (editButton) editButton.onclick = () => openEditor(id);
        const targetButton = row.querySelector("[data-action=target]");
        if (targetButton) targetButton.onclick = () => openTarget(id);
        row.querySelector("[data-action=remove]").onclick = () => removeItem(data.items.find(i => String(i.id) === id));
        const bought = row.querySelector("[data-action=bought]");
        if (bought) bought.onclick = async () => {
            const { ok } = await api(`/api/collection/${id}`, { method: "PATCH", body: { kind: "owned" } });
            if (ok) { showMessage(true, t("collection_moved_owned")); load(); }
        };
    });
}

// Take an item out (the card's ✕, the window's "Tirar da coleção")
async function removeItem(item) {
    if (!confirm(t("collection_remove_confirm"))) return false;
    const { ok } = await api(`/api/collection/${item.id}`, { method: "DELETE" });
    if (ok) await load();
    return ok;
}

// An owned game's details in a window over the grid (user, 2026-10-11: not inside the card); each
// change is saved at once and says so, the grid is drawn again on closing
const dialog = document.getElementById("item-dialog");
let editing = null;          // the id of the item in the window
let reloadOnClose = false;   // its edition changed: its name and prices are the new edition's
function openEditor(id) {
    const item = data.items.find(i => String(i.id) === id);
    editing = id;
    const body = document.getElementById("item-dialog-body");
    body.innerHTML = `
        <div class="d-flex gap-3 align-items-start">
            <img class="dialog-cover ${coverClass(item.image)}" src="${esc(item.image || "")}" alt="">
            <div class="flex-grow-1 min-w-0">
                <h2 id="item-dialog-title" class="h5 mb-0">${esc(localName(item) || "")}</h2>
                <div class="small text-body-secondary">${esc(item.platform_name || "")}</div>
                <button type="button" class="btn btn-link btn-sm p-0 text-start" data-edition-toggle aria-expanded="false" aria-controls="edition-change">
                    ${esc(t("collection_edition"))}: <span data-edition-name>…</span> · ${esc(t("collection_edition_change_link"))}</button>
            </div>
            <button type="button" class="btn-close" data-close aria-label="${esc(t("collection_edit_done"))}"></button>
        </div>
        <form id="edition-change" class="row g-2 mt-1 d-none" novalidate>
            <div class="col-12"><label class="form-label small text-body-secondary mb-0 d-block">${esc(t("collection_edition"))}
                <select class="form-select form-select-sm" name="edition" disabled><option>…</option></select></label></div>
            <div class="col-12 d-none" data-typed>
                <div class="input-group input-group-sm">
                    <input name="typed" class="form-control" maxlength="100" placeholder="${esc(t("collection_other_edition_placeholder"))}"
                           aria-label="${esc(t("collection_other_edition"))}">
                    <button type="submit" class="btn btn-secondary">${t("collection_edition_change")}</button>
                </div>
            </div>
        </form>
        <p class="small text-body-secondary mt-2 mb-0">${esc(t("collection_saved_automatically"))}</p>
        ${ownedControls(item)}
        <div class="d-flex align-items-center gap-2 border-top pt-2 mt-3">
            <button type="button" class="btn btn-link btn-sm text-danger px-0" data-remove>${esc(t("collection_remove_from"))}</button>
            <span class="small text-success ms-auto" data-saved role="status"></span>
            <button type="button" class="btn btn-primary btn-sm" data-close>${t("collection_done")}</button>
        </div>`;
    const saved = body.querySelector("[data-saved]");
    const done = ok => {                       // "✓ Guardado" for a moment, or what went wrong
        saved.className = `small ms-auto ${ok === true ? "text-success" : "text-danger"}`;
        saved.textContent = ok === true ? t("collection_saved") : ok;
        clearTimeout(done.timer);
        if (ok === true) done.timer = setTimeout(() => saved.textContent = "", 2500);
    };
    const save = async (field, value) => {
        const { ok, data: answer } = await api(`/api/collection/${id}`, { method: "PATCH", body: { [field]: value } });
        if (!ok) { done(t(`error_${answer?.error || "unknown"}`)); return false; }
        const numeric = ["hours", "achievements", "achievements_total"].includes(field);
        item[field] = typeof value === "boolean" ? value : numeric ? (value ? Number(String(value).replace(",", ".")) : null) : value || null;
        data.stats = recount();
        renderStats();
        done(true);
        return true;
    };
    const press = (button, on) => {           // a pressed button in its colour (a status: its badge's)
        button.setAttribute("aria-pressed", on);
        button.classList.toggle(button.dataset.on, on);
    };
    body.querySelectorAll("[data-choice] , [data-toggle]").forEach(b => press(b, b.getAttribute("aria-pressed") === "true"));
    body.querySelectorAll("[data-choice]").forEach(button => button.onclick = async () => {
        const field = button.dataset.choice, group = body.querySelectorAll(`[data-choice="${field}"]`);
        const before = [...group].find(b => b.getAttribute("aria-pressed") === "true");
        group.forEach(b => press(b, b === button));
        const ok = field === "score" ? await saveScore(button.dataset.value) : await save(field, button.dataset.value);
        if (!ok) group.forEach(b => press(b, b === before));
    });
    body.querySelectorAll("[data-toggle]").forEach(button => button.onclick = async () => {
        const on = button.getAttribute("aria-pressed") !== "true";
        press(button, on);
        if (!await save(button.dataset.toggle, on)) press(button, !on);
    });
    body.querySelectorAll("[data-field]").forEach(input => input.onchange = async () => {
        if (await save(input.dataset.field, input.value) && input.dataset.field.startsWith("achievements"))
            body.querySelector("[data-progress]").innerHTML = progressBar(item);
    });
    // the score is the user's review of the game (game page): one per game, kept in step on every item of it
    const saveScore = async value => {
        if (item.score_locked) return false;
        const { ok, data: answer } = await api(`/api/games/${item.game_id}/reviews/mine/score`, { method: "PUT", body: { score: value } });
        if (!ok) { done(t(`error_${answer?.error || "unknown"}`)); return false; }
        data.items.filter(i => i.game_id === item.game_id).forEach(i => i.score = answer.score);
        done(true);
        return true;
    };
    if (item.score_locked) body.querySelectorAll('[data-choice="score"]').forEach(b => b.disabled = true);
    const editionForm = body.querySelector("#edition-change"), toggle = body.querySelector("[data-edition-toggle]");
    toggle.onclick = () => toggle.setAttribute("aria-expanded", !editionForm.classList.toggle("d-none"));
    body.querySelector("[data-remove]").onclick = async () => { if (await removeItem(item)) dialog.close(); };
    body.querySelectorAll("[data-close]").forEach(b => b.onclick = () => dialog.close());
    dialog.showModal();
    loadEditionChange(item);
    loadDlc(item, body, done);
}

// A wish's target price (user, 2026-10-16: custom alerts) in the edit window (market.js targetForm): the bell
// and an e-mail when the best new or used price gets to it (collection_service.deal_reason, wish_alert_service)
function openTarget(id) {
    const item = data.items.find(i => String(i.id) === id);
    editing = id;
    const body = document.getElementById("item-dialog-body");
    const prices = [item.best_price, item.used?.price].filter(p => p != null);
    body.innerHTML = targetForm({ image: item.image, name: localName(item), platform: item.platform_name,
                                  now: prices.length ? Math.min(...prices) : null, target: item.target_price });
    bindTargetForm(dialog, body, id, target => {
        reloadOnClose = true;          // the server says whether it's there already
        showMessage(true, t(target ? "target_saved" : "target_cleared"));
    });
}

// The game's DLC and expansions from IGDB (dlc_service), ticked as owned; each tick is saved at once
async function loadDlc(item, body, done) {
    const box = body.querySelector("[data-dlc]");
    if (!box) return;
    const response = await fetch(`/api/collection/${item.id}/dlc`).catch(() => null);
    const answer = response?.ok ? await response.json() : null;
    if (!answer) return box.textContent = t("error_igdb_unavailable");
    if (!answer.addons.length) return box.textContent = t(answer.no_igdb ? "dlc_no_igdb" : "dlc_none");
    const owned = new Set(answer.owned);
    box.className = "";
    box.innerHTML = `
        <div class="dlc-list">${answer.addons.map(a => `
            <label class="dlc-row">
                <input type="checkbox" class="form-check-input flex-none" value="${a.igdb_id}" ${owned.has(a.igdb_id) ? "checked" : ""}>
                ${a.cover ? `<img src="${esc(a.cover)}" alt="" loading="lazy">` : `<span class="dlc-cover-none"></span>`}
                <span class="min-w-0"><span class="d-block">${esc(a.name)}</span>
                    <span class="small text-body-secondary">${esc(t(`dlc_type_${a.type}`))}${a.year ? ` · ${a.year}` : ""}</span></span>
            </label>`).join("")}</div>
        <div class="small text-body-secondary mt-1">${esc(t("dlc_source"))}</div>`;
    box.querySelectorAll("input").forEach(input => input.onchange = async () => {
        const chosen = [...box.querySelectorAll("input:checked")].map(i => Number(i.value));
        const { ok, data: result } = await api(`/api/collection/${item.id}/dlc`, { method: "PUT", body: { owned: chosen } });
        if (!ok) {
            input.checked = !input.checked;
            return done(t(`error_${result?.error || "unknown"}`));
        }
        item.dlc = { owned: result.owned, total: result.total };
        done(true);
    });
}

// The item's edition in the edit window: one we know is saved when picked, a named one with "Mudar"
async function loadEditionChange(item) {
    const form = document.getElementById("edition-change");
    const choices = await editionChoices(item.game_id);
    const current = `id:${item.edition_id}`;
    form.edition.innerHTML = [...choices, { value: "other", label: t("collection_other_edition") }].map(c =>
        `<option value="${esc(c.value)}" ${c.value === current ? "selected" : ""}>${esc(c.label)}</option>`).join("");
    form.edition.disabled = false;
    const name = document.querySelector("[data-edition-name]");
    if (name) name.textContent = choices.find(c => c.value === current)?.label || t("collection_other_edition");
    const save = async () => {
        const { ok, data: answer } = await api(`/api/collection/${item.id}`, { method: "PATCH", body: editionBody(form.edition.value, form.typed.value) });
        if (!ok) return showMessage(false, t(`error_${answer?.error || "unknown"}`));
        reloadOnClose = true;
        showMessage(true, t("collection_edition_saved"));
    };
    form.edition.onchange = () => {
        const other = form.edition.value === "other";
        form.querySelector("[data-typed]").classList.toggle("d-none", !other);
        other ? form.typed.focus() : save();
    };
    form.onsubmit = event => { event.preventDefault(); save(); };
}
dialog.onclick = event => { if (event.target === dialog) dialog.close(); };      // a click outside the window

// "Adicionar um jogo" opens its window; ✕ or a click outside closes it
const addWindow = document.getElementById("add-dialog");
document.getElementById("open-add").onclick = () => addWindow.showModal();
addWindow.onclick = event => { if (event.target === addWindow) addWindow.close(); };
addWindow.querySelectorAll("[data-close]").forEach(b => b.onclick = () => addWindow.close());
dialog.onclose = async () => {
    if (reloadOnClose) {
        reloadOnClose = false;
        await load();
    }
    renderItems();
    document.querySelector(`#items [data-id="${editing}"] [data-action=edit]`)?.focus();
};

// The statistics again after an edit in the page (the server counts them the same way)
function recount() {
    const owned = data.items.filter(i => i.kind === "owned");
    const statuses = {};
    owned.forEach(i => { if (i.status) statuses[i.status] = (statuses[i.status] || 0) + 1; });
    const withTotal = owned.filter(i => i.achievements_total);
    return { ...data.stats, statuses, hours: owned.reduce((sum, i) => sum + (i.hours || 0), 0),
             completed: owned.filter(i => i.status === "finished").length,
             achievements: withTotal.reduce((sum, i) => sum + (i.achievements || 0), 0),
             achievements_total: withTotal.reduce((sum, i) => sum + i.achievements_total, 0) };
}

// Who sees the collection: private, or public with its page and its link to share
function renderSharing() {
    const open = data.public, page = `/user/${encodeURIComponent(currentUser.username)}/collection`;
    document.getElementById("public-icon").innerHTML = icon(open ? "globe" : "lock", 20);
    document.getElementById("public-title").textContent = t(open ? "collection_public_on" : "collection_public_off");
    document.getElementById("public-text").textContent = t(open ? "collection_public_on_text" : "collection_public_off_text");
    document.getElementById("public-actions").classList.toggle("d-none", !open);
    const link = document.getElementById("public-page");
    link.href = page;
    link.textContent = t("collection_public_see");
    document.getElementById("public-copy").onclick = async event => {
        try {
            await navigator.clipboard.writeText(location.origin + page);
            event.target.textContent = t("collection_link_copied");
        } catch (e) {
            event.target.textContent = location.origin + page;        // no clipboard: the link to copy by hand
        }
        setTimeout(() => event.target.textContent = t("collection_copy_link"), 2500);
    };
}

async function load() {
    const response = await fetch("/api/collection");
    document.getElementById("loading").classList.add("d-none");
    if (!response.ok) return showMessage(false, t("error_unknown"));
    data = await response.json();
    document.getElementById("public-switch").checked = data.public;
    document.getElementById("alerts-switch").checked = data.wish_alerts;
    renderSharing();
    renderStats();
    renderItems();
    document.getElementById("content").classList.remove("d-none");
}

// A game not in the collection yet, from the catalogue or (one no store sells) IGDB (user, 2026-10-07):
// its Standard edition goes onto the open tab; a game IGDB has and we don't is created first
// Which edition (user, 2026-10-11: a "Lumière Edition" that neither the stores nor IGDB list): the
// game's editions, IGDB's we don't have, or one the user names. Used to add a game and to change one
async function editionChoices(gameId) {
    const [ours, igdb] = await Promise.all([
        fetch(`/api/games/${gameId}/editions`).then(r => r.ok ? r.json() : []).catch(() => []),
        fetch(`/api/igdb/games/${gameId}/editions`).then(r => r.ok ? r.json() : []).catch(() => []),   // IGDB down: ours only
    ]);
    return [...ours.map(e => ({ value: `id:${e.id}`, label: localName(e) })),
            ...igdb.map(name => ({ value: `new:${name}`, label: name }))];
}

// What to send for a choice: {edition_id} or {new_edition}
function editionBody(value, typed) {
    if (value === "other") return { new_edition: typed.trim() };
    return value.startsWith("id:") ? { edition_id: Number(value.slice(3)) } : { new_edition: value.slice(4) };
}

async function addGame(gameId, editionId) {
    const form = document.getElementById("add-step-edition");
    const [choices, game] = await Promise.all([editionChoices(gameId),
                                               fetch(`/api/games/${gameId}`).then(r => r.ok ? r.json() : null).catch(() => null)]);
    const chosen = editionId ? `id:${editionId}` : choices[0]?.value || "other";
    form.innerHTML = `
        ${game ? `<p class="mb-2"><strong>${esc(localName(game, "title"))}</strong> <span class="text-body-secondary small">${esc(game.platform_name)}</span></p>` : ""}
        <fieldset>
            <legend class="h6">${t(kind === "owned" ? "collection_which_edition_owned" : "collection_which_edition_wish")}</legend>
            ${[...choices, { value: "other", label: t("collection_other_edition") }].map((c, i) => `
                <div class="form-check">
                    <input class="form-check-input" type="radio" name="edition" id="edition-${i}" value="${esc(c.value)}" ${c.value === chosen ? "checked" : ""}>
                    <label class="form-check-label" for="edition-${i}">${esc(c.label)}</label>
                </div>`).join("")}
            <input name="typed" class="form-control form-control-sm mt-1" maxlength="100" ${chosen === "other" ? "" : "disabled"}
                   placeholder="${esc(t("collection_other_edition_placeholder"))}" aria-label="${esc(t("collection_other_edition"))}">
        </fieldset>
        ${kind === "owned" ? `
        <fieldset class="mt-3">
            <legend class="h6">${t("collection_format")}</legend>
            ${["physical", "digital"].map(x => `
                <div class="form-check form-check-inline">
                    <input class="form-check-input" type="radio" name="format" id="format-${x}" value="${x}" ${x === "physical" ? "checked" : ""}>
                    <label class="form-check-label" for="format-${x}">${t(`format_${x}`)}</label>
                </div>`).join("")}
        </fieldset>` : ""}
        <div class="d-flex gap-2 justify-content-end mt-3">
            <button type="button" class="btn btn-sm btn-secondary" data-back>${t("collection_back")}</button>
            <button type="submit" class="btn btn-sm btn-primary">${t("collection_add_this")}</button>
        </div>`;
    form.querySelectorAll("[name=edition]").forEach(r => r.onchange = () => {
        form.typed.disabled = form.edition.value !== "other";
        if (!form.typed.disabled) form.typed.focus();
    });
    form.querySelector("[data-back]").onclick = () => showAddStep("game");
    form.onsubmit = async event => {
        event.preventDefault();
        const { ok, data: answer } = await api("/api/collection", { body: { kind, game_id: gameId, ...editionBody(form.edition.value, form.typed.value),
                                                                    ...(kind === "owned" ? { format: form.format.value } : {}) } });
        if (!ok) return showMessage(false, t(`error_${answer?.error || "unknown"}`));
        document.getElementById("add-dialog").close();
        await load();
        showMessage(true, t(kind === "owned" ? "collection_added_owned" : "collection_added_wish"));
    };
    showAddStep("edition");
}

function showAddStep(step) {
    document.getElementById("add-step-game").classList.toggle("d-none", step !== "game");
    document.getElementById("add-step-edition").classList.toggle("d-none", step !== "edition");
    if (step === "game") clearAddSearch();
}
document.getElementById("add-dialog").addEventListener("close", () => showAddStep("game"));

const clearAddSearch = gamePicker({
    search: document.getElementById("add-search"),
    results: document.getElementById("add-results"),
    igdbButton: document.getElementById("add-igdb"),
    igdbResults: document.getElementById("add-igdb-results"),
}, addGame, code => showMessage(false, t(`error_${code}`)));

// The link in a wishlist alert e-mail (?alerts_off=…) works without logging in
async function alertsOffFromLink() {
    const token = new URLSearchParams(location.search).get("alerts_off");
    if (!token) return false;
    history.replaceState(null, "", location.pathname);
    const { ok, data: answer } = await api("/api/collection/alerts-off", { body: { token } });
    showMessage(ok, ok ? t("collection_alerts_off_done") : t(`error_${answer?.error || "unknown"}`));
    return true;
}

async function start() {
    applyI18n();
    const fromLink = await alertsOffFromLink();
    await renderAccountArea();
    if (!currentUser && fromLink) return document.getElementById("loading").classList.add("d-none");
    if (!currentUser) return location.replace(`/account?next=${encodeURIComponent(location.pathname + location.search)}`);
    document.getElementById("sort").onchange = event => { sortBy[kind] = event.target.value; renderItems(); };
    document.getElementById("filter-text").oninput = renderItems;
    document.getElementById("public-switch").onchange = async e => {
        const { ok } = await api("/api/collection/settings", { method: "PUT", body: { public: e.target.checked } });
        if (ok) { data.public = e.target.checked; renderSharing(); }
        else e.target.checked = !e.target.checked;
    };
    document.getElementById("alerts-switch").onchange = async e => {
        const { ok } = await api("/api/collection/settings", { method: "PUT",
                                                               body: { wish_alerts: e.target.checked, lang: LANG } });
        if (ok) data.wish_alerts = e.target.checked;
        else e.target.checked = !e.target.checked;
    };
    load();
}
start();
