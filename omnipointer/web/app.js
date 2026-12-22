"use strict";
(() => {
  const params = new URLSearchParams(location.search);
  if (params.get("t")) {
    sessionStorage.setItem("ompToken", params.get("t"));
    history.replaceState(null, "", location.pathname);
  }
  const token = sessionStorage.getItem("ompToken") || "";
  const $ = (s) => document.querySelector(s);
  const stage = $("#stage");
  const ICON = { windows: "🪟", macos: "🍎", android: "🤖", firetv: "📺", linux: "🐧" };

  let state = null;
  let view = { scale: 0.1, ox: 0, oy: 0 };
  let drag = null;
  const els = new Map();
  const cursor = document.createElement("div");
  cursor.id = "cursor";
  stage.appendChild(cursor);

  async function api(path, body) {
    const res = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers: { "X-OMP-Token": token, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || res.statusText);
    return data;
  }

  const bbox = (d) => {
    const m = d.monitors.length ? d.monitors : [[0, 0, 1920, 1080]];
    const x0 = Math.min(...m.map((r) => r[0])), y0 = Math.min(...m.map((r) => r[1]));
    const x1 = Math.max(...m.map((r) => r[0] + r[2])), y1 = Math.max(...m.map((r) => r[1] + r[3]));
    return { x0, y0, w: x1 - x0, h: y1 - y0 };
  };
  const size = (d) => { const b = bbox(d); return [b.w * d.scale, b.h * d.scale]; };
  const label = (d) => (d.settings && d.settings.label) || d.name;

  function fitView() {
    if (!state || !state.devices.length) return;
    let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
    for (const d of state.devices) {
      const [w, h] = size(d);
      minx = Math.min(minx, d.x); miny = Math.min(miny, d.y);
      maxx = Math.max(maxx, d.x + w); maxy = Math.max(maxy, d.y + h);
    }
    const W = stage.clientWidth, H = stage.clientHeight, pad = 60;
    const s = Math.min((W - 2 * pad) / (maxx - minx), (H - 2 * pad) / (maxy - miny), 0.35);
    view = { scale: s, ox: (W - (maxx - minx) * s) / 2 - minx * s, oy: (H - (maxy - miny) * s) / 2 - miny * s };
  }

  function overlaps(a) {
    const [aw, ah] = size(a);
    return state.devices.some((b) => {
      if (b.id === a.id) return false;
      const [bw, bh] = size(b);
      return a.x < b.x + bw - 0.5 && a.x + aw > b.x + 0.5 && a.y < b.y + bh - 0.5 && a.y + ah > b.y + 0.5;
    });
  }

  function snap(d, nx, ny) {
    const [w, h] = size(d);
    const th = 14 / view.scale;
    let bx = { v: nx, dist: th }, by = { v: ny, dist: th };
    for (const o of state.devices) {
      if (o.id === d.id) continue;
      const [ow, oh] = size(o);
      for (const c of [o.x + ow, o.x - w, o.x, o.x + ow - w]) {
        const dist = Math.abs(c - nx);
        if (dist < bx.dist) bx = { v: c, dist };
      }
      for (const c of [o.y + oh, o.y - h, o.y, o.y + oh - h]) {
        const dist = Math.abs(c - ny);
        if (dist < by.dist) by = { v: c, dist };
      }
    }
    return [Math.round(bx.v), Math.round(by.v)];
  }

  function place(el, d) {
    const [w, h] = size(d);
    el.style.left = `${view.ox + d.x * view.scale}px`;
    el.style.top = `${view.oy + d.y * view.scale}px`;
    el.style.width = `${w * view.scale}px`;
    el.style.height = `${h * view.scale}px`;
    el.classList.toggle("overlap", overlaps(d));
  }

  function renderStage() {
    if (!drag) fitView();
    const seen = new Set();
    for (const d of state.devices) {
      seen.add(d.id);
      let el = els.get(d.id);
      if (!el) {
        el = document.createElement("div");
        el.className = "screen";
        el.dataset.id = d.id;
        el.addEventListener("pointerdown", onDown);
        el.addEventListener("dblclick", () => api("/api/identify", { id: d.id }).catch(showErr));
        stage.appendChild(el);
        els.set(d.id, el);
      }
      el.classList.toggle("controller", d.id === state.controller);
      el.classList.toggle("active", d.id === state.active);
      el.classList.toggle("offline", !d.online);
      const sig = JSON.stringify([d.monitors, label(d), d.platform, view.scale, d.scale]);
      if (el.dataset.sig !== sig) {
        el.dataset.sig = sig;
        el.replaceChildren();
        const b = bbox(d), s = d.scale * view.scale;
        for (const m of d.monitors) {
          const mon = document.createElement("div");
          mon.className = "monitor";
          Object.assign(mon.style, { left: `${(m[0] - b.x0) * s}px`, top: `${(m[1] - b.y0) * s}px`,
                                     width: `${m[2] * s}px`, height: `${m[3] * s}px` });
          el.appendChild(mon);
        }
        const l = document.createElement("div");
        l.className = "label";
        l.textContent = `${ICON[d.platform] || "💻"} ${label(d)}`;
        const sub = document.createElement("div");
        sub.className = "sub";
        sub.textContent = `${b.w}×${b.h}`;
        el.append(l, sub);
      }
      if (!drag || drag.id !== d.id) place(el, d);
    }
    for (const [id, el] of els) if (!seen.has(id)) { el.remove(); els.delete(id); }

    const act = state.devices.find((d) => d.id === state.active && d.online);
    cursor.style.display = act && !state.local_mode ? "block" : "none";
    if (act) {
      cursor.style.left = `${view.ox + state.cursor[0] * view.scale}px`;
      cursor.style.top = `${view.oy + state.cursor[1] * view.scale}px`;
    }
  }

  function onDown(ev) {
    const id = ev.currentTarget.dataset.id;
    const d = state.devices.find((x) => x.id === id);
    if (!d) return;
    drag = { id, el: ev.currentTarget, sx: ev.clientX, sy: ev.clientY, ox: d.x, oy: d.y, moved: false };
    ev.currentTarget.setPointerCapture(ev.pointerId);
    ev.currentTarget.classList.add("dragging");
  }

  stage.addEventListener("pointermove", (ev) => {
    if (!drag) return;
    const d = state.devices.find((x) => x.id === drag.id);
    const dx = (ev.clientX - drag.sx) / view.scale, dy = (ev.clientY - drag.sy) / view.scale;
    if (Math.abs(ev.clientX - drag.sx) + Math.abs(ev.clientY - drag.sy) > 3) drag.moved = true;
    [d.x, d.y] = snap(d, drag.ox + dx, drag.oy + dy);
    place(drag.el, d);
  });

  async function endDrag() {
    if (!drag) return;
    const { el, moved } = drag;
    el.classList.remove("dragging");
    drag = null;
    if (moved) await saveLayout();
  }
  stage.addEventListener("pointerup", endDrag);
  stage.addEventListener("pointercancel", endDrag);

  async function saveLayout() {
    try {
      state = await api("/api/layout", { devices: state.devices.map((d) => ({ id: d.id, x: d.x, y: d.y, scale: d.scale })) });
      render();
    } catch (e) { showErr(e); }
  }

  function autoArrange() {
    const order = [...state.devices].sort((a, b) => (b.id === state.controller) - (a.id === state.controller));
    let x = 0;
    for (const d of order) { d.x = x; d.y = 0; x += size(d)[0]; }
    saveLayout();
  }

  let cardsSig = "";
  function renderCards() {
    const box = $("#devices");
    if (box.contains(document.activeElement) && document.activeElement.tagName !== "BUTTON") return;
    const sig = JSON.stringify([state.controller, state.active, state.devices.map((d) =>
      [d.id, d.name, d.online, d.capture, d.monitors, d.scale, d.settings])]);
    if (sig === cardsSig) return;
    cardsSig = sig;
    box.replaceChildren();
    for (const d of state.devices) {
      const card = document.createElement("div");
      card.className = "card" + (d.id === state.active ? " is-active" : "");
      const title = document.createElement("div");
      title.className = "title";
      const icon = document.createElement("span");
      icon.textContent = ICON[d.platform] || "💻";
      const name = document.createElement("input");
      name.value = label(d);
      name.title = "Rename (display only)";
      name.addEventListener("change", () => api("/api/settings", { id: d.id, label: name.value }).then(setState).catch(showErr));
      const badge = document.createElement("span");
      badge.className = "badge " + (d.id === state.controller ? "ctl" : d.online ? "on" : "");
      badge.textContent = d.id === state.controller ? "controller" : d.online ? "online" : "offline";
      title.append(icon, name, badge);

      const b = bbox(d);
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = `${d.platform} · ${d.monitors.length} display(s) · ${b.w}×${b.h}` + (d.id === state.home ? " · hub" : "");

      const row1 = document.createElement("div");
      row1.className = "row";
      const ident = document.createElement("button");
      ident.textContent = "Identify";
      ident.disabled = !d.online;
      ident.onclick = () => api("/api/identify", { id: d.id }).catch(showErr);
      row1.append(ident);
      if (d.capture !== "none" && d.id !== state.controller && d.online) {
        const ctl = document.createElement("button");
        ctl.className = "primary";
        ctl.textContent = d.capture === "trackpad" ? "Use as controller (trackpad)" : "Use this mouse & keyboard";
        ctl.onclick = () => api("/api/controller", { id: d.id }).then(setState).catch(showErr);
        row1.append(ctl);
      }
      if (!d.online) {
        const forget = document.createElement("button");
        forget.textContent = "Forget";
        forget.onclick = () => api("/api/forget", { id: d.id }).then(setState).catch(showErr);
        row1.append(forget);
      }

      const row2 = document.createElement("div");
      row2.className = "row";
      const l2 = document.createElement("label");
      l2.textContent = "Ctrl ↔ ⌘";
      const sel = document.createElement("select");
      for (const [v, t] of [["auto", "Auto (swap between Mac & PC)"], ["swap", "Always swap"], ["none", "Never swap"]]) {
        const o = new Option(t, v);
        o.selected = (d.settings.modifier_map || "auto") === v;
        sel.add(o);
      }
      sel.onchange = () => api("/api/settings", { id: d.id, modifier_map: sel.value }).then(setState).catch(showErr);
      row2.append(l2, sel);

      const row3 = document.createElement("div");
      row3.className = "row";
      const l3 = document.createElement("label");
      l3.textContent = `Size ×${d.scale.toFixed(2)}`;
      const rng = document.createElement("input");
      Object.assign(rng, { type: "range", min: "0.25", max: "3", step: "0.05", value: String(d.scale) });
      rng.title = "Adjust if this screen feels too fast/slow or doesn't line up (e.g. HiDPI)";
      rng.oninput = () => { d.scale = Number(rng.value); l3.textContent = `Size ×${d.scale.toFixed(2)}`; renderStage(); };
      rng.onchange = () => saveLayout();
      row3.append(l3, rng);

      card.append(title, meta, row1, row2, row3);
      box.appendChild(card);
    }
  }

  function render() {
    if (!state) return;
    $("#code").textContent = state.code;
    document.querySelectorAll(".code-inline").forEach((e) => (e.textContent = state.code));
    renderStage();
    renderCards();
  }

  function setState(s) { state = s; render(); }

  function showErr(e) {
    const st = $("#status");
    st.textContent = String(e.message || e);
    st.className = "status err";
  }

  async function poll() {
    try {
      const s = await api("/api/state");
      if (drag) {
        const cur = state.devices.find((d) => d.id === drag.id);
        const inc = s.devices.find((d) => d.id === drag.id);
        if (cur && inc) { inc.x = cur.x; inc.y = cur.y; }
      }
      state = s;
      const online = s.devices.filter((d) => d.online).length;
      const st = $("#status");
      st.textContent = `${online} device(s) online · hub: ${s.hub_name}`;
      st.className = "status ok";
      render();
    } catch (e) {
      showErr(token ? e : new Error("Open the link printed by `omnipointer host` (it contains the access token)."));
    }
    setTimeout(poll, 250);
  }

  $("#copy").onclick = () => state && navigator.clipboard.writeText(state.code);
  $("#identify-all").onclick = () => api("/api/identify", {}).catch(showErr);
  $("#arrange").onclick = autoArrange;
  window.addEventListener("resize", render);
  poll();
})();
