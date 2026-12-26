// Apply the saved appearance before first paint. Shared by the public sites.
(function () {
  var root = document.documentElement;
  var KEY = 'mlife-theme';

  try {
    var saved = localStorage.getItem(KEY);
    if (saved === 'light' || saved === 'dark') root.setAttribute('data-theme', saved);
  } catch (e) {
    // Storage blocked: follow the system setting.
  }
  if (!root.hasAttribute('data-theme')) {
    root.dataset.theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }

  function isDark() {
    var chosen = root.getAttribute('data-theme');
    if (chosen) return chosen === 'dark';
    return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  }

  document.addEventListener('DOMContentLoaded', function () {
    var toggle = document.querySelector('[data-theme-toggle]');
    if (toggle) {
      var sync = function () {
        var dark = isDark();
        toggle.setAttribute('aria-pressed', dark ? 'true' : 'false');
        toggle.setAttribute('title', dark ? 'Switch to light theme' : 'Switch to dark theme');
      };
      sync();
      toggle.addEventListener('click', function () {
        var next = isDark() ? 'light' : 'dark';
        root.setAttribute('data-theme', next);
        try {
          localStorage.setItem(KEY, next);
        } catch (e) {
          // Not persisted; the choice still applies to this page.
        }
        sync();
      });
    }

    var notLive = document.querySelectorAll('a[data-live="false"]');
    for (var i = 0; i < notLive.length; i++) {
      notLive[i].removeAttribute('href');
      notLive[i].setAttribute('aria-disabled', 'true');
    }
  });
})();
