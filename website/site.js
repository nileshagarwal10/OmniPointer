"use strict";
(async () => {
  const base = location.href.replace(/[#?].*$/, "").replace(/\/(index\.html)?$/, "");
  document.querySelectorAll(".base").forEach((e) => (e.textContent = base));
  document.querySelectorAll(".base-apk").forEach((e) => (e.textContent = `${base}/downloads/OmniPointer-Android.apk`));

  document.querySelectorAll(".copy").forEach((b) => b.addEventListener("click", async () => {
    const text = document.getElementById(b.dataset.copy).textContent;
    try { await navigator.clipboard.writeText(text); } catch {
      const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
      document.execCommand("copy"); t.remove();
    }
    b.textContent = "Copied"; setTimeout(() => (b.textContent = "Copy"), 1500);
  }));

  const ua = navigator.userAgent;
  const os = /Android|AFT|Silk/i.test(ua) ? "android" : /Mac/i.test(ua) && !/iPhone|iPad/.test(ua) ? "macos"
    : /Win/i.test(ua) ? "windows" : /Linux|X11/i.test(ua) ? "linux" : null;
  const names = { windows: "Download for Windows", macos: "Get it for macOS", android: "Download for Android", linux: "Get it for Linux" };

  let manifest = null;
  try { manifest = await (await fetch("downloads/manifest.json", { cache: "no-store" })).json(); } catch { /* offline preview */ }

  const human = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
  const files = {};
  if (manifest) {
    for (const f of manifest.files) files[f.name] = f;
    const wheel = manifest.files.find((f) => f.name.endsWith(".whl"));
    if (wheel) files.wheel = wheel;
    document.getElementById("version-pill").textContent = `v${manifest.version}`;
    document.getElementById("footer-version").textContent = manifest.version;
    document.getElementById("built").textContent = `Built ${new Date(manifest.built).toLocaleString()}`;
    document.getElementById("sums").textContent = manifest.files.map((f) => `${f.sha256}  ${f.name}`).join("\n");
  } else {
    document.getElementById("sums").textContent = "manifest not available";
  }

  document.querySelectorAll("[data-file]").forEach((a) => {
    const f = files[a.dataset.file];
    if (f) a.href = `downloads/${encodeURIComponent(f.name)}`;
    else if (manifest) { a.classList.add("disabled"); a.textContent += " (not available)"; }
  });
  document.querySelectorAll("[data-meta]").forEach((p) => {
    const f = files[p.dataset.meta];
    if (f) p.textContent = `${f.name} · ${human(f.size)}`;
  });

  if (os) {
    const card = document.querySelector(`.dl[data-os="${os}"]`);
    if (card) {
      card.classList.add("recommended");
      card.parentElement.prepend(card);
      const btn = document.getElementById("primary-dl");
      btn.textContent = names[os];
      const direct = card.querySelector(".btn.primary[data-file]");
      btn.href = direct && !direct.classList.contains("disabled") ? direct.href : "#download";
    }
  }
})();
