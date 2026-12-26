"use strict";
(async () => {
  const base = new URL('./', location.href).href.replace(/\/$/, '');
  document.querySelectorAll(".cmd span.base").forEach((e) => (e.textContent = base));

  const desk = document.querySelector("[data-screen-tour]");
  if (desk) tourScreens(desk);

  const ua = navigator.userAgent;
  const os = /Android|AFT|Silk/i.test(ua) ? "android" : /Mac/i.test(ua) && !/iPhone|iPad/.test(ua) ? "macos"
    : /Win/i.test(ua) ? "windows" : /Linux|X11/i.test(ua) ? "linux" : null;
  const names = { windows: "Download for Windows", macos: "Download for Mac", android: "Download for Android", linux: "Get it for Linux" };

  let manifest = null;
  try {
    const response = await fetch("downloads/manifest.json", { cache: "no-store" });
    if (response.ok) manifest = await response.json();
  } catch { /* The availability notice below also covers offline mirrors. */ }

  const human = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
  const files = {};
  if (manifest) {
    for (const f of manifest.files) files[f.name] = f;
    const wheel = manifest.files.find((f) => f.name.endsWith(".whl"));
    if (wheel) files.wheel = wheel;
    if (manifest.version) {
      document.getElementById("version-pill").textContent = `v${manifest.version}`;
      document.getElementById("footer-version").textContent = manifest.version;
    }
    document.getElementById("built").textContent = `Built ${new Date(manifest.built).toLocaleString()}`;
    document.getElementById("sums").textContent = manifest.files.map((f) => `${f.sha256}  ${f.name}`).join("\n");
  } else {
    document.getElementById("sums").textContent = "manifest not available";
    document.getElementById("version-pill").textContent = "Release information unavailable";
  }

  document.querySelectorAll("[data-file]").forEach((a) => {
    const f = files[a.dataset.file];
    if (f) a.href = f.url || `downloads/${encodeURIComponent(f.name)}`;
    else {
      a.classList.add("disabled");
      a.removeAttribute("href");
      a.setAttribute("aria-disabled", "true");
      a.textContent += " (not available)";
    }
  });
  document.querySelectorAll("[data-meta]").forEach((p) => {
    const f = files[p.dataset.meta];
    if (f) p.textContent = `${f.name} · ${human(f.size)}`;
  });

  // On the public website the buttons download from the GitHub release, which counts every download.
  if (manifest && manifest.repo && manifest.files.some((f) => f.url)) {
    downloadCounts(manifest.repo).then((counts) => {
      const many = (n) => `${n.toLocaleString("en-US")} download${n === 1 ? "" : "s"}`;
      document.querySelectorAll("[data-meta]").forEach((p) => {
        const f = files[p.dataset.meta];
        if (f && f.url && p.dataset.meta in counts) p.textContent += ` · ${many(counts[p.dataset.meta])}`;
      });
      const total = Object.values(counts).reduce((a, b) => a + b, 0);
      const el = document.getElementById("downloads-total");
      if (el) { el.textContent = ` · ${many(total)}`; el.title = "Downloads of every release, as counted by GitHub"; }
    }, () => { /* GitHub unreachable or rate-limited: no counts */ });
  }

  if (os) {
    const card = document.querySelector(`.dl[data-os="${os}"]`);
    if (card) {
      card.classList.add("recommended");
      card.parentElement.prepend(card);
      const btn = document.getElementById("primary-dl");
      btn.textContent = names[os];
      const direct = card.querySelector(".primary[data-file]");
      btn.href = direct && !direct.classList.contains("disabled") ? direct.href : "#download";
    }
  }
})();

// Downloads of each file, summed over every release (the wheel's name changes with the version). GitHub answers 60
// requests an hour per visitor without signing in, so the answer is kept for 10 minutes.
async function downloadCounts(repo) {
  const key = `omnipointer-downloads:${repo}`;
  try {
    const kept = JSON.parse(localStorage.getItem(key));
    if (kept && Date.now() - kept.at < 600000) return kept.counts;
  } catch { /* no storage */ }
  const r = await fetch(`https://api.github.com/repos/${repo}/releases?per_page=100`);
  if (!r.ok) throw new Error(`GitHub answered ${r.status}`);
  const counts = {};
  for (const release of await r.json()) {
    for (const a of release.assets || []) {
      const name = a.name.endsWith(".whl") ? "wheel" : a.name;
      counts[name] = (counts[name] || 0) + a.download_count;
    }
  }
  try { localStorage.setItem(key, JSON.stringify({ at: Date.now(), counts })); } catch { /* no storage */ }
  return counts;
}

// The picture at the top: the pointer tours the screens, crossing only where they touch, and the screen it's on
// lights up, as in the layout page. Without JavaScript, or when motion is reduced, it rests on the PC.
function tourScreens(desk) {
  const scr = {};
  for (const name of ["mac", "pc", "phone", "tv"]) scr[name] = desk.querySelector(`.scr.${name}`);
  const pointer = desk.querySelectorAll(".cursor, .clipchip");
  // Where it goes: the screen, x and y as fractions of that screen, and how long it rests there (0: it passes by).
  const route = [["pc", .42, .45, 900], ["phone", .45, .55, 1300], ["mac", .5, .5, 1300],
                 ["pc", .2, .72, 0], ["tv", .42, .45, 1300]];
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const t0 = performance.now();
  let trips = [], boxes = [], cycle = 1, lit = "pc", frame = 0, visible = true, running = false;

  function plan() {   // the route in pixels, as trips from one resting place to the next
    boxes = Object.entries(scr).map(([name, e]) =>
      [name, e.offsetLeft, e.offsetTop, e.offsetLeft + e.offsetWidth, e.offsetTop + e.offsetHeight]);
    const stops = route.map(([name, fx, fy, rest]) => {
      const e = scr[name];
      return { x: e.offsetLeft + fx * e.offsetWidth, y: e.offsetTop + fy * e.offsetHeight, rest };
    });
    trips = [];
    let path = [stops[0]];
    for (let i = 1; i <= stops.length; i++) {
      const p = stops[i % stops.length];
      path.push(p);
      if (!p.rest) continue;
      let len = 0;
      for (let k = 1; k < path.length; k++) len += Math.hypot(path[k].x - path[k - 1].x, path[k].y - path[k - 1].y);
      trips.push({ path, len, wait: path[0].rest, ms: 250 + 1.6 * len });
      path = [p];
    }
    cycle = trips.reduce((sum, t) => sum + t.wait + t.ms, 0);
  }

  function at(now) {   // where the pointer is at this moment
    let t = (now - t0) % cycle;
    for (const { path, len, wait, ms } of trips) {
      if (t < wait + ms) {
        const u = Math.max(0, t - wait) / ms;
        let s = len * (u < .5 ? 4 * u ** 3 : 1 - (2 - 2 * u) ** 3 / 2);   // speeds up, then slows down
        for (let k = 1; k < path.length; k++) {
          const a = path[k - 1], b = path[k], d = Math.hypot(b.x - a.x, b.y - a.y);
          if (s <= d || k === path.length - 1) {
            const f = d ? Math.min(s / d, 1) : 1;
            return [a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f];
          }
          s -= d;
        }
      }
      t -= wait + ms;
    }
    return [trips[0].path[0].x, trips[0].path[0].y];
  }

  function light(name) {
    if (name === lit) return;
    scr[lit].classList.remove("active");
    scr[name].classList.add("active");
    lit = name;
  }

  function step(now) {
    frame = 0;
    if (!running) return;
    const [x, y] = at(now);
    for (const e of pointer) e.style.transform = `translate(${x}px, ${y}px)`;
    const box = boxes.find(([, l, t, r, b]) => x >= l && x <= r && y >= t && y <= b);
    if (box) light(box[0]);   // between two screens, the one it left stays lit
    if (visible) frame = requestAnimationFrame(step);
  }

  function start() {
    running = true;
    desk.classList.add("tour");
    plan();
    if (!frame) step(performance.now());
  }

  function stop() {
    running = false;
    cancelAnimationFrame(frame);
    frame = 0;
    desk.classList.remove("tour");
    for (const e of pointer) e.style.transform = "";
    light("pc");
  }

  new ResizeObserver(() => running && plan()).observe(desk);
  new IntersectionObserver(([entry]) => {   // no work while the picture is scrolled out of view
    visible = entry.isIntersecting;
    if (visible && running && !frame) frame = requestAnimationFrame(step);
  }).observe(desk);
  still.addEventListener("change", () => (still.matches ? stop() : start()));
  if (!still.matches) start();
}
