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
  let saveSeq = 0;
  let previews = localStorage.getItem("ompPreviews") !== "0";
  const pendingScale = new Map();
  const els = new Map();
  const shots = new Map();      // "id:index" -> { seq, url } of the latest screen preview
  const fetching = new Set();
  const linkLayer = document.createElement("div");
  linkLayer.id = "links";
  stage.appendChild(linkLayer);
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

  // ------------------------------------------------------------ send files
  let uploading = null;   // { to, count, done } while dropped files are handed to the hub

  /** A screen or card that takes dropped files and folders for device `id`. */
  function dropTarget(el, id) {
    const hasFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
    el.addEventListener("dragover", (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      el.classList.add("drop");
    });
    el.addEventListener("dragleave", () => el.classList.remove("drop"));
    el.addEventListener("drop", (e) => {
      e.preventDefault();
      e.stopPropagation();
      el.classList.remove("drop");
      const d = state && state.devices.find((x) => x.id === id);
      if (!d || !d.online) return showErr(new Error("That device is offline"));
      if (uploading) return showErr(new Error("Wait until the files being sent are on their way"));
      // Entries must be taken while the drop event lasts; reading them can happen later.
      const entries = [...(e.dataTransfer.items || [])].filter((i) => i.kind === "file")
        .map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
      const files = [...e.dataTransfer.files];
      dropped(entries, files).then((items) => sendFiles(d, items)).catch(showErr);
    });
  }

  async function dropped(entries, files) {
    if (!entries.length) return files.map((file) => ({ file, path: file.name }));
    const out = [];
    const walk = async (entry, prefix) => {
      if (entry.isFile) {
        out.push({ file: await new Promise((ok, fail) => entry.file(ok, fail)), path: prefix + entry.name });
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        for (;;) {
          const batch = await new Promise((ok, fail) => reader.readEntries(ok, fail));
          if (!batch.length) break;
          for (const e of batch) await walk(e, `${prefix}${entry.name}/`);
        }
      }
    };
    for (const e of entries) await walk(e, "");
    return out;
  }

  async function sendFiles(d, items) {
    if (!items.length) return showErr(new Error("Nothing to send (empty folder?)"));
    const batch = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => (b % 36).toString(36)).join("");
    uploading = { to: label(d), count: items.length, done: 0 };
    renderTransfers();
    try {
      for (const it of items) {
        const res = await fetch(`/api/upload?b=${batch}&name=${encodeURIComponent(it.path)}`,
                                { method: "POST", headers: { "X-OMP-Token": token }, body: it.file });
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || res.statusText);
        uploading.done++;
        renderTransfers();
      }
      setState(await api("/api/send", { id: d.id, batch }));
    } catch (e) {
      showErr(e);
    } finally {
      uploading = null;
      renderTransfers();
    }
  }

  let transfersSig = "";
  function renderTransfers() {
    const rows = [];
    if (uploading) {
      rows.push({ state: "sending", pct: uploading.done / uploading.count,
                  text: `Getting ${uploading.count} file(s) ready for ${uploading.to}… ${uploading.done}/${uploading.count}` });
    }
    for (const x of (state && state.transfers) || []) {
      const pct = x.total ? x.done / x.total : 1;
      const end = x.state === "done" ? " ✓" : x.state === "failed" ? ` — ${x.error}` : ` · ${Math.floor(pct * 100)}%`;
      rows.push({ state: x.state, pct: x.state === "failed" ? 1 : pct,
                  text: `${x.clipboard ? "Copied " : ""}${x.what}: ${x.from} → ${x.to}${end}` });
    }
    const sig = JSON.stringify(rows);
    if (sig === transfersSig) return;
    transfersSig = sig;
    const box = $("#transfers");
    box.querySelectorAll(".xfer").forEach((e) => e.remove());
    for (const r of rows) {
      const div = document.createElement("div");
      div.className = `xfer ${r.state}`;
      div.textContent = r.text;
      const bar = document.createElement("div");
      bar.className = "bar";
      const fill = document.createElement("i");
      fill.style.width = `${Math.round(r.pct * 100)}%`;
      bar.appendChild(fill);
      div.appendChild(bar);
      box.appendChild(div);
    }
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
    const th = 18 / view.scale;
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
        dropTarget(el, d.id);
        stage.appendChild(el);
        els.set(d.id, el);
      }
      el.classList.toggle("controller", d.id === state.controller);
      el.classList.toggle("active", d.id === state.active);
      el.classList.toggle("offline", !d.online);
      el.classList.toggle("unavailable", d.online && d.accepting === false);
      el.title = d.number ? `Ctrl+Alt+F${d.number}: jump here` : "";
      const sig = JSON.stringify([d.monitors, label(d), d.platform, view.scale, d.scale, d.number, d.status]);
      if (el.dataset.sig !== sig) {
        el.dataset.sig = sig;
        el.replaceChildren();
        const b = bbox(d), s = d.scale * view.scale;
        d.monitors.forEach((m, i) => {
          const mon = document.createElement("div");
          mon.className = "monitor";
          mon.dataset.idx = i;
          Object.assign(mon.style, { left: `${(m[0] - b.x0) * s}px`, top: `${(m[1] - b.y0) * s}px`,
                                     width: `${m[2] * s}px`, height: `${m[3] * s}px` });
          el.appendChild(mon);
        });
        if (d.number) {
          const n = document.createElement("div");
          n.className = "num";
          n.textContent = d.number;
          el.appendChild(n);
        }
        const l = document.createElement("div");
        l.className = "label";
        l.textContent = `${ICON[d.platform] || "💻"} ${label(d)}`;
        const sub = document.createElement("div");
        sub.className = "sub";
        sub.textContent = d.online && d.accepting === false ? `⚠ ${d.status}` : `${b.w}×${b.h}`;
        el.append(l, sub);
      }
      paintShots(el, d);
      if (!drag || drag.id !== d.id) place(el, d);
    }
    for (const [id, el] of els) if (!seen.has(id)) { el.remove(); els.delete(id); }
    renderLinks();

    const act = state.devices.find((d) => d.id === state.active && d.online);
    cursor.style.display = act && !state.local_mode ? "block" : "none";
    if (act) {
      cursor.style.left = `${view.ox + state.cursor[0] * view.scale}px`;
      cursor.style.top = `${view.oy + state.cursor[1] * view.scale}px`;
    }
  }

  // Live previews: each screen's latest image, fetched with the token when the hub has a newer one.
  function paintShots(el, d) {
    el.querySelectorAll(".monitor").forEach((mon) => {
      const i = Number(mon.dataset.idx), seq = (d.snaps || [])[i], key = `${d.id}:${i}`;
      const shot = shots.get(key);
      const url = previews && shot ? `url("${shot.url}")` : "";
      if (mon.style.backgroundImage !== url) mon.style.backgroundImage = url;
      if (previews && seq && (!shot || shot.seq !== seq) && !fetching.has(key)) loadShot(d.id, i, seq);
    });
  }

  async function loadShot(id, i, seq) {
    const key = `${id}:${i}`;
    fetching.add(key);
    try {
      const res = await fetch(`/api/snap?d=${encodeURIComponent(id)}&i=${i}`, { headers: { "X-OMP-Token": token } });
      if (!res.ok) return;
      const url = URL.createObjectURL(await res.blob());
      const old = shots.get(key);
      shots.set(key, { seq, url });
      if (old) URL.revokeObjectURL(old.url);
      const el = els.get(id), d = state && state.devices.find((x) => x.id === id);
      if (el && d) paintShots(el, d);
    } catch (e) { /* the next poll retries */ } finally { fetching.delete(key); }
  }

  // Blue lines: where the pointer crosses from one device to another.
  let linksSig = "";
  function renderLinks() {
    const segs = drag ? [] : (state.links || []);
    const sig = JSON.stringify([segs, view]);
    if (sig === linksSig) return;
    linksSig = sig;
    linkLayer.replaceChildren();
    for (const [x1, y1, x2, y2] of segs) {
      const s = document.createElement("div");
      s.className = "link";
      const left = view.ox + Math.min(x1, x2) * view.scale, top = view.oy + Math.min(y1, y2) * view.scale;
      Object.assign(s.style, x1 === x2
        ? { left: `${left - 2}px`, top: `${top}px`, width: "4px", height: `${Math.abs(y2 - y1) * view.scale}px` }
        : { left: `${left}px`, top: `${top - 2}px`, width: `${Math.abs(x2 - x1) * view.scale}px`, height: "4px" });
      linkLayer.appendChild(s);
    }
  }

  function onDown(ev) {
    const id = ev.currentTarget.dataset.id;
    const d = state.devices.find((x) => x.id === id);
    if (!d) return;
    drag = { id, el: ev.currentTarget, sx: ev.clientX, sy: ev.clientY, ox: d.x, oy: d.y, moved: false };
    ev.currentTarget.setPointerCapture(ev.pointerId);
    ev.currentTarget.classList.add("dragging");
    renderLinks();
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
    const { el, moved, id } = drag;
    el.classList.remove("dragging");
    drag = null;
    if (moved) {
      const d = state.devices.find((x) => x.id === id);
      if (d) resolveOverlap(d);
      await saveLayout();
    } else render();
  }
  stage.addEventListener("pointerup", endDrag);
  stage.addEventListener("pointercancel", endDrag);

  // Dropped on top of another screen: slide it out to the nearest place where it just touches.
  function resolveOverlap(d) {
    if (!overlaps(d)) return;
    const [w, h] = size(d);
    let best = null;
    for (const o of state.devices) {
      if (o.id === d.id) continue;
      const [ow, oh] = size(o);
      for (const [x, y] of [[o.x - w, d.y], [o.x + ow, d.y], [d.x, o.y - h], [d.x, o.y + oh]]) {
        const cost = Math.abs(x - d.x) + Math.abs(y - d.y);
        if ((!best || cost < best.cost) && !overlaps({ ...d, x, y })) best = { x, y, cost };
      }
    }
    if (best) { d.x = Math.round(best.x); d.y = Math.round(best.y); }
  }

  async function saveLayout() {
    saveSeq++;  // polls issued before this save must not overwrite it
    try {
      state = await api("/api/layout", { devices: state.devices.map((d) => ({ id: d.id, x: d.x, y: d.y, scale: d.scale })) });
      applyLocalEdits(state);
      render();
    } catch (e) { showErr(e); }
  }

  // Edits in progress (dragging a screen, moving a Size slider) win over polled state.
  function applyLocalEdits(s) {
    for (const [id, scale] of pendingScale) {
      const d = s.devices.find((x) => x.id === id);
      if (d) d.scale = scale;
    }
    if (drag) {
      const cur = state.devices.find((d) => d.id === drag.id);
      const inc = s.devices.find((d) => d.id === drag.id);
      if (cur && inc) { inc.x = cur.x; inc.y = cur.y; }
    }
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
    const ae = document.activeElement;
    const typing = box.contains(ae) && (ae.tagName === "SELECT" || (ae.tagName === "INPUT" && ae.type !== "range"));
    if (typing || pendingScale.size) return;
    const sig = JSON.stringify([state.controller, state.active, state.devices.map((d) =>
      [d.id, d.name, d.online, d.capture, d.monitors, d.scale, d.settings, d.number, d.accepting, d.status, d.keys])]);
    if (sig === cardsSig) return;
    cardsSig = sig;
    box.replaceChildren();
    for (const d of state.devices) {
      const devId = d.id;
      const card = document.createElement("div");
      card.className = "card" + (d.id === state.active ? " is-active" : "");
      dropTarget(card, devId);
      const title = document.createElement("div");
      title.className = "title";
      const icon = document.createElement("span");
      icon.textContent = ICON[d.platform] || "💻";
      const name = document.createElement("input");
      name.value = label(d);
      name.title = "Rename (display only)";
      name.addEventListener("change", () => api("/api/settings", { id: devId, label: name.value }).then(setState).catch(showErr));
      const badge = document.createElement("span");
      const unavailable = d.online && d.accepting === false;
      badge.className = "badge " + (d.id === state.controller ? "ctl" : unavailable ? "warn" : d.online ? "on" : "");
      badge.textContent = d.id === state.controller ? "controller" : unavailable ? d.status : d.online ? "online" : "offline";
      title.append(icon, name, badge);

      const b = bbox(d);
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = `${d.platform} · ${d.monitors.length} display(s) · ${b.w}×${b.h}` + (d.id === state.home ? " · hub" : "");
      const keyline = document.createElement("div");
      keyline.className = "meta keys";
      if (d.number) {
        keyline.textContent = d.id === state.controller
          ? "#1 · Ctrl+Alt+F1 brings the pointer back here"
          : `#${d.number} · Ctrl+Alt+F${d.number} jumps here`;
      }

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
      } else if (d.id !== state.hub) {
        const bye = document.createElement("button");
        bye.textContent = "Disconnect";
        bye.title = "Drop this device from the group. It stays out until you reconnect it from the device itself.";
        bye.onclick = () => {
          if (confirm(`Disconnect ${label(d)}? It stays disconnected until you reconnect it from that device.`)) {
            api("/api/disconnect", { id: d.id }).then(setState).catch(showErr);
          }
        };
        row1.append(bye);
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
      Object.assign(rng, { type: "range", min: "0.2", max: "3", step: "0.05", value: String(d.scale) });
      rng.title = "How big this screen is in the layout. Smaller = the pointer moves faster on it.";
      rng.oninput = () => {
        const v = Number(rng.value);
        pendingScale.set(devId, v);
        const cur = state.devices.find((x) => x.id === devId);
        if (cur) cur.scale = v;
        l3.textContent = `Size ×${v.toFixed(2)}`;
        renderStage();
      };
      rng.onchange = async () => {
        await saveLayout();
        pendingScale.delete(devId);
        render();
      };
      row3.append(l3, rng);
      const hint = document.createElement("div");
      hint.className = "hint";
      hint.textContent = "Smaller = pointer moves faster on this screen";

      const rows = [title, meta, keyline, row1];
      if (d.platform === "firetv" && d.online) {
        // Fire OS blocks the TV's own ADB, so the hub sends every key through it over Wi-Fi.
        const k = d.keys || { state: "off", text: "" };
        const tv = document.createElement("div");
        tv.className = "row";
        const txt = document.createElement("span");
        txt.className = "hint";
        txt.textContent = {
          ready: "Keyboard: every key works",
          connecting: "Keyboard: connecting to the TV's ADB debugging…",
          asking: "Keyboard: on the TV, tick \"Always allow\" and choose OK",
          failed: `Keyboard: ${k.text}`,
        }[k.state] || "Arrows, OK or Back not working on the TV?";
        tv.append(txt);
        if (!["ready", "connecting", "asking"].includes(k.state)) {
          const en = document.createElement("button");
          en.textContent = "Enable all keys";
          en.title = "Arrows, OK, Back and typing everywhere on the TV, through its ADB debugging. " +
            "The TV asks \"Allow USB debugging?\" once.";
          en.onclick = () => api("/api/keys", { id: d.id }).then(setState).catch(showErr);
          tv.append(en);
        }
        rows.push(tv);
      }
      card.append(...rows, row2, row3, hint);
      box.appendChild(card);
    }
  }

  function render() {
    if (!state) return;
    $("#code").textContent = state.code;
    document.querySelectorAll(".code-inline").forEach((e) => (e.textContent = state.code));
    renderStage();
    renderCards();
    renderTransfers();
    const clip = $("#clipboard");
    if (document.activeElement !== clip) clip.checked = !!state.share_clipboard;
  }

  function setState(s) { state = s; render(); }

  function showErr(e) {
    const st = $("#status");
    st.textContent = String(e.message || e);
    st.className = "status err";
  }

  async function poll() {
    try {
      const seq = saveSeq;
      const s = await api(previews ? "/api/state?snaps=1" : "/api/state");
      if (seq === saveSeq) {   // otherwise a save happened meanwhile and this snapshot is stale
        applyLocalEdits(s);
        state = s;
        const online = s.devices.filter((d) => d.online).length;
        const st = $("#status");
        st.textContent = `${online} device(s) online · hub: ${s.hub_name}`;
        st.className = "status ok";
        render();
      }
    } catch (e) {
      showErr(token ? e : new Error("Open the link printed by `omnipointer host` (it contains the access token)."));
    }
    setTimeout(poll, 250);
  }

  $("#copy").onclick = () => state && navigator.clipboard.writeText(state.code);
  $("#identify-all").onclick = () => api("/api/identify", {}).catch(showErr);
  $("#arrange").onclick = autoArrange;
  const toggle = $("#previews");
  toggle.checked = previews;
  toggle.onchange = () => {
    previews = toggle.checked;
    localStorage.setItem("ompPreviews", previews ? "1" : "0");
    render();
  };
  const clipToggle = $("#clipboard");
  clipToggle.onchange = () => api("/api/options", { share_clipboard: clipToggle.checked }).then(setState).catch(showErr);
  // Files dropped anywhere else must not make the browser open them.
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());
  window.addEventListener("resize", render);
  poll();
})();
