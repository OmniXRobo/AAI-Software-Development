/* Offline maps and GIS (own small Web Mercator renderer: no internet, no external library) and the Patch and Version
   manager. Map positions come only from imported data; a trip's status changes only by a recorded event. */
(() => {
  "use strict";
  const { h, api, t, tr, label, confirmed, rowOpens, show, readable, empty, pill, fmt, guarded, table, can, toast, PAGES, projectScope, ALL_PROJECTS } = window.AAI;
  const SVG = "http://www.w3.org/2000/svg";

  Object.assign(window.I18N.en, {
    mp_layers: "Layers", mp_import: "Import map data", mp_file: "File (GeoJSON or MBTiles)", mp_attr: "Source and licence (attribution)",
    mp_project: "Project (empty = shared)", mp_filter: "Show", mp_all: "All", mp_features: "Features", mp_next: "Next status",
    mp_note: "Positions come only from imported data. Trip status changes only by a recorded event (who and when); no live GPS is shown.",
    mp_fit: "Fit", mp_none: "No map data yet. Import a GeoJSON file (countries, cities, depots, routes, trips) or an MBTiles tile set.",
    vs_version: "Version", vs_last: "Last patch", vs_upload: "Verify a patch", vs_sha: "Published SHA-256 checksum",
    vs_note: "Patches are named AAI_Software_Factory_Patch_NNN.zip and applied in order with AAI stopped: aai patch apply ID. A data backup and a copy of every replaced file are kept for rollback (aai patch rollback ID).",
    vs_history: "Update history", vs_apply: "To apply, run on the server",
  });
  Object.assign(window.I18N.ar, {
    mp_layers: "الطبقات", mp_import: "استيراد بيانات الخريطة", mp_file: "الملف (GeoJSON أو MBTiles)", mp_attr: "المصدر والترخيص",
    mp_project: "المشروع (فارغ = مشترك)", mp_filter: "عرض", mp_all: "الكل", mp_features: "العناصر", mp_next: "الحالة التالية",
    mp_note: "المواقع من البيانات المستوردة فقط. تتغير حالة الرحلة فقط بحدث مسجل (من ومتى)؛ لا يوجد تتبع GPS مباشر.",
    mp_fit: "ملاءمة", mp_none: "لا توجد بيانات خرائط بعد. استورد ملف GeoJSON (دول، مدن، مستودعات، مسارات، رحلات) أو مجموعة بلاطات MBTiles.",
    vs_version: "الإصدار", vs_last: "آخر تحديث", vs_upload: "التحقق من تحديث", vs_sha: "رمز التحقق SHA-256 المنشور",
    vs_note: "التحديثات باسم AAI_Software_Factory_Patch_NNN.zip وتُطبق بالترتيب مع إيقاف AAI: aai patch apply ID. تُحفظ نسخة احتياطية للبيانات ونسخة من كل ملف مستبدل للتراجع (aai patch rollback ID).",
    vs_history: "سجل التحديثات", vs_apply: "للتطبيق، شغّل على الخادم",
  });
  const field = (label, el) => h("label", {}, h("span", {}, label), el);
  const STATUS_COLOR = { planned: "#607d8b", approved: "#1565c0", in_progress: "#ef6c00", arrived: "#2e7d32", cancelled: "#9e9e9e" };
  const NEXT = { planned: "approved", approved: "in_progress", in_progress: "arrived" };

  // ---------------- Web Mercator ----------------
  const TS = 256;
  const lon2x = (lon, z) => ((lon + 180) / 360) * TS * 2 ** z;
  const lat2y = (lat, z) => { const r = (Math.max(-85, Math.min(85, lat)) * Math.PI) / 180; return ((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2) * TS * 2 ** z; };
  const x2lon = (x, z) => (x / (TS * 2 ** z)) * 360 - 180;
  const y2lat = (y, z) => { const n = Math.PI - (2 * Math.PI * y) / (TS * 2 ** z); return (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n))); };

  function mapView(state) {
    const wrap = h("div", { class: "map-wrap", testid: "map", role: "application", "aria-label": "map" });
    const tiles = h("div"); const svg = document.createElementNS(SVG, "svg");
    const attr = h("div", { class: "map-attr" });
    const ctl = h("div", { class: "map-ctl" }, h("button", { class: "btn", onclick: () => zoomBy(1) }, "+"), h("button", { class: "btn", onclick: () => zoomBy(-1) }, "−"),
      h("button", { class: "btn", onclick: () => fit() }, t("mp_fit")));
    wrap.append(tiles, svg, ctl, attr);
    const v = { lon: 54.5, lat: 24.5, z: 7 };
    const size = () => [wrap.clientWidth || 800, wrap.clientHeight || 520];
    const origin = () => { const [w, hh] = size(); return [lon2x(v.lon, v.z) - w / 2, lat2y(v.lat, v.z) - hh / 2]; };
    const px = (c) => { const [ox, oy] = origin(); return [lon2x(c[0], v.z) - ox, lat2y(c[1], v.z) - oy]; };
    function el(tag, a, text) { const e = document.createElementNS(SVG, tag); for (const [k, val] of Object.entries(a)) e.setAttribute(k, val); if (text !== undefined) e.textContent = text; return e; }
    function draw() {
      const [w, hh] = size(); const [ox, oy] = origin();
      tiles.replaceChildren(); svg.replaceChildren();
      const tl = state.layers.find((l) => l.kind === "mbtiles" && state.visible.has(l.id));
      if (tl) {
        const n = 2 ** v.z;
        for (let tx = Math.floor(ox / TS); tx <= Math.floor((ox + w) / TS); tx++) for (let ty = Math.floor(oy / TS); ty <= Math.floor((oy + hh) / TS); ty++) {
          if (ty < 0 || ty >= n) continue; const wx = ((tx % n) + n) % n;
          const img = h("img", { class: "tile", alt: "", src: `/api/maps/layers/${tl.id}/tiles/${v.z}/${wx}/${ty}` });
          img.style.left = `${tx * TS - ox}px`; img.style.top = `${ty * TS - oy}px`; img.onerror = () => img.remove(); tiles.append(img);
        }
      } else {
        const step = v.z >= 8 ? 0.5 : v.z >= 5 ? 1 : v.z >= 3 ? 5 : 15;
        for (let lo = Math.ceil(x2lon(ox, v.z) / step) * step; lo <= x2lon(ox + w, v.z); lo += step) { const x = lon2x(lo, v.z) - ox; svg.append(el("line", { x1: x, y1: 0, x2: x, y2: hh, stroke: "#c9d3dd", "stroke-width": 1 })); }
        for (let la = Math.ceil(y2lat(oy + hh, v.z) / step) * step; la <= y2lat(oy, v.z); la += step) { const y = lat2y(la, v.z) - oy; svg.append(el("line", { x1: 0, y1: y, x2: w, y2: y, stroke: "#c9d3dd", "stroke-width": 1 })); }
      }
      for (const { layer, fc } of state.vectors) {
        if (!state.visible.has(layer.id)) continue;
        for (const f of fc.features) {
          const p = f.properties || {};
          if (state.filter && state.filter !== "*" && (p.status || p.kind || "") !== state.filter) continue;
          const col = STATUS_COLOR[p.status] || "#6a1b9a"; const g = f.geometry;
          const lines = g.type === "LineString" ? [g.coordinates] : g.type === "MultiLineString" ? g.coordinates : [];
          const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
          const pts = g.type === "Point" ? [g.coordinates] : g.type === "MultiPoint" ? g.coordinates : [];
          polys.forEach((poly) => svg.append(el("path", { d: poly.map((ring) => "M" + ring.map((c) => px(c).join(",")).join("L") + "Z").join(" "), fill: "rgba(21,101,192,.12)", stroke: "#1565c0", "stroke-width": 1 })));
          lines.forEach((ln) => {
            svg.append(el("polyline", { points: ln.map((c) => px(c).join(",")).join(" "), fill: "none", stroke: col, "stroke-width": 4, "stroke-dasharray": p.status === "planned" ? "8 6" : "", class: p.status === "in_progress" ? "pulse" : "" }));
            const a = px(ln[0]); const b = px(ln[ln.length - 1]);
            svg.append(el("circle", { cx: a[0], cy: a[1], r: 6, fill: "#fff", stroke: col, "stroke-width": 3 }));
            svg.append(el("circle", { cx: b[0], cy: b[1], r: p.status === "arrived" ? 10 : 6, fill: p.status === "arrived" ? col : "#fff", stroke: col, "stroke-width": 3 }));
            if (p.name) svg.append(el("text", { x: (a[0] + b[0]) / 2 + 6, y: (a[1] + b[1]) / 2 - 6, "font-size": 12, fill: "#1b2430" }, `${p.name}${p.status ? ` (${p.status})` : ""}`));
          });
          pts.forEach((c) => { const q = px(c); svg.append(el("circle", { cx: q[0], cy: q[1], r: 6, fill: col, stroke: "#fff", "stroke-width": 2 }));
            if (p.name) svg.append(el("text", { x: q[0] + 9, y: q[1] + 4, "font-size": 12, fill: "#1b2430" }, `${p.name}${p.status ? ` (${p.status})` : ""}`)); });
        }
      }
      attr.textContent = state.layers.filter((l) => state.visible.has(l.id)).map((l) => l.meta.attribution).filter(Boolean).join(" · ");
    }
    function zoomBy(d) { v.z = Math.max(1, Math.min(18, v.z + d)); draw(); }
    function fit() {
      const bb = state.layers.filter((l) => state.visible.has(l.id)).map((l) => l.meta.bbox || l.meta.bounds).filter(Boolean);
      if (!bb.length) return draw();
      const [minx, miny, maxx, maxy] = [Math.min(...bb.map((b) => b[0])), Math.min(...bb.map((b) => b[1])), Math.max(...bb.map((b) => b[2])), Math.max(...bb.map((b) => b[3]))];
      v.lon = (minx + maxx) / 2; v.lat = (miny + maxy) / 2; const [w, hh] = size();
      v.z = 1; while (v.z < 16 && lon2x(maxx, v.z + 1) - lon2x(minx, v.z + 1) < w * 0.8 && lat2y(miny, v.z + 1) - lat2y(maxy, v.z + 1) < hh * 0.8) v.z++;
      draw();
    }
    let drag = null;
    wrap.addEventListener("pointerdown", (e) => { if (e.target.closest("button")) return; drag = [e.clientX, e.clientY, lon2x(v.lon, v.z), lat2y(v.lat, v.z)]; wrap.setPointerCapture(e.pointerId); });
    wrap.addEventListener("pointermove", (e) => { if (!drag) return; v.lon = x2lon(drag[2] - (e.clientX - drag[0]), v.z); v.lat = y2lat(drag[3] - (e.clientY - drag[1]), v.z); draw(); });
    wrap.addEventListener("pointerup", () => { drag = null; });
    wrap.addEventListener("wheel", (e) => { e.preventDefault(); zoomBy(e.deltaY < 0 ? 1 : -1); }, { passive: false });
    return { wrap, draw, fit };
  }

  PAGES.maps = (page) => projectScope(page, maps, { first: ALL_PROJECTS });
  async function maps(pid, page, projects) {
    const layers = await api("GET", `/api/maps/layers${pid ? `?project_id=${pid}` : ""}`);
    const state = { layers, visible: new Set(layers.map((l) => l.id)), vectors: [], filter: "*" };
    for (const l of layers.filter((x) => x.kind === "geojson")) state.vectors.push({ layer: l, fc: await api("GET", `/api/maps/layers/${l.id}/geojson`) });
    const m = mapView(state);
    const values = new Set(); state.vectors.forEach(({ fc }) => fc.features.forEach((f) => values.add(f.properties.status || f.properties.kind || "")));
    const filter = h("select", { testid: "map-filter" }, h("option", { value: "*" }, t("mp_all")), [...values].filter(Boolean).map((x) => h("option", { value: x }, label(x))));
    filter.addEventListener("change", () => { state.filter = filter.value; m.draw(); });
    const layerList = h("div", {}, layers.map((l) => { const cb = h("input", { type: "checkbox", checked: true });
      cb.addEventListener("change", () => { cb.checked ? state.visible.add(l.id) : state.visible.delete(l.id); m.draw(); });
      return h("label", { class: "row" }, cb, h("span", {}, `${l.name} (${l.kind}${l.meta.features ? `, ${l.meta.features}` : ""})`), h("span", { class: "muted" }, l.meta.attribution),
        can("project.write") ? h("button", { class: "btn danger", onclick: () => guarded(async () => { if (!await confirmed(`${t("delete")}: ${l.name}?`, t("delete"))) return; await api("DELETE", `/api/maps/layers/${l.id}`); window.AAI.route(); }) }, "✖") : null); }));
    const featRows = [];
    state.vectors.forEach(({ layer, fc }) => fc.features.forEach((f) => featRows.push({ layer, f })));
    const features = h("div", { class: "table-wrap" }, h("table", { testid: "map-features" }, h("tbody", {}, featRows.map(({ layer, f }) => h("tr", {},
      h("td", {}, layer.name), h("td", {}, f.properties.name || f.id), h("td", {}, f.properties.kind || f.geometry.type),
      h("td", {}, f.properties.status ? pill(f.properties.status) : ""), h("td", {}, f.properties.status_at ? `${fmt(f.properties.status_at)} · ${f.properties.status_by}` : ""),
      h("td", {}, can("task.create") && NEXT[f.properties.status] ? h("button", { class: "btn", onclick: () => guarded(async () => {
        await api("POST", `/api/maps/layers/${layer.id}/features/${encodeURIComponent(f.id)}/status`, { status: NEXT[f.properties.status] }); window.AAI.route();
      }) }, `${t("mp_next")}: ${NEXT[f.properties.status]}`) : null))))));
    page.append(h("div", { class: "card" }, h("p", { class: "muted" }, t("mp_note")), h("div", { class: "row" }, h("span", {}, t("mp_filter")), filter),
      layers.length ? m.wrap : h("p", { class: "empty" }, t("mp_none"))),
    h("div", { class: "two" }, h("div", { class: "card" }, h("h3", {}, t("mp_layers")), layerList), h("div", { class: "card" }, h("h3", {}, t("mp_features")), features)));
    if (can("project.write")) {
      const file = h("input", { type: "file", accept: ".geojson,.json,.mbtiles", testid: "map-file" }); const name = h("input", {}); const attr = h("input", { placeholder: "© OpenStreetMap contributors, ODbL" });
      const proj = h("select", {}, h("option", { value: "" }, "—"), projects.map((p) => h("option", { value: p.id }, p.name)));
      if (pid) proj.value = String(pid);
      page.append(h("div", { class: "card" }, h("h3", {}, t("mp_import")), h("div", { class: "grid-2" }, field(t("mp_file"), file), field(t("name"), name), field(t("mp_attr"), attr), field(t("mp_project"), proj)),
        h("button", { class: "btn primary", onclick: () => guarded(async () => {
          const fl = file.files[0]; if (!fl) return;
          const kind = fl.name.toLowerCase().endsWith(".mbtiles") ? "mbtiles" : "geojson";
          const q = new URLSearchParams({ name: name.value || fl.name, attribution: attr.value, kind }); if (proj.value) q.set("project_id", proj.value);
          await api("POST", `/api/maps/layers?${q}`, new Blob([await fl.arrayBuffer()], { type: "application/octet-stream" })); window.AAI.route();
        }) }, t("mp_import"))));
    }
    requestAnimationFrame(() => m.fit());
  }

  // ---------------- patches and versions ----------------
  PAGES.versions = async (page) => {
    const d = await api("GET", "/api/patches");
    page.append(h("div", { class: "grid" }, h("div", { class: "card stat" }, h("div", { class: "value", dir: "ltr" }, d.version), h("div", { class: "label" }, t("vs_version"))),
      h("div", { class: "card stat" }, h("div", { class: "value" }, d.last_patch ? String(d.last_patch).padStart(3, "0") : "—"), h("div", { class: "label" }, t("vs_last")))),
    h("div", { class: "card" }, h("p", { class: "muted" }, t("vs_note")), h("h3", {}, t("vs_history")),
      table(["version", "title", "status", "message", "uploaded_at", "applied_at", "rolled_back_at"], d.history.map((r) => ({ ...r, uploaded_at: fmt(r.uploaded_at), applied_at: fmt(r.applied_at), rolled_back_at: fmt(r.rolled_back_at) })), null, "patch-history")));
    if (can("system.control")) {
      const file = h("input", { type: "file", accept: ".zip" }); const sha = h("input", { dir: "ltr", placeholder: "64 hex characters" }); const out = h("div");
      page.append(h("div", { class: "card" }, h("h3", {}, t("vs_upload")), h("div", { class: "grid-2" }, field("ZIP", file), field(t("vs_sha"), sha)),
        h("button", { class: "btn primary", onclick: () => guarded(async () => {
          const fl = file.files[0]; if (!fl) return;
          const r = await api("POST", `/api/patches?name=${encodeURIComponent(fl.name)}&sha256=${encodeURIComponent(sha.value.trim())}`, new Blob([await fl.arrayBuffer()], { type: "application/zip" }));
          out.replaceChildren(pill(r.status), r.problems.length ? h("ul", {}, r.problems.map((p) => h("li", {}, p))) : "",
            r.apply_command ? h("p", {}, `${t("vs_apply")}: `, h("code", { dir: "ltr" }, r.apply_command)) : "");
          toast(r.status, r.status !== "verified");
        }) }, t("vs_upload")), out));
    }
  };
})();
