// Shared Fold to Fauna clock. Only the design studio reads or writes preview preferences.
(function () {
  const root = document.documentElement;
  const url = new URL(location.href);
  const params = url.searchParams;
  root.dataset.pal ||= params.get('pal') || 'sky';
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');

  function unfold(mark, delay = 0) {
    if (reduced.matches || mark.classList.contains('morph') || !mark.getClientRects().length) return;
    mark.getAnimations({subtree: true}).forEach(animation => animation.cancel());
    const panels = mark.querySelectorAll('polygon');
    if (!panels.length) {
      mark.animate([
        {transform: 'scale(.78) rotate(-9deg)'},
        {transform: 'scale(1.08) rotate(3deg)'},
        {transform: 'none'}
      ], {duration: 620, delay, easing: 'ease-out'});
      return;
    }
    panels.forEach((panel, index) => {
      // Project each flap about its actual crease, not the centre of the logo.
      const a = panel.points.getItem(0);
      const b = panel.points.getItem(1);
      panel.style.transformOrigin = `${a.x}px ${a.y}px`;
      const rotate = angle => `rotate3d(${b.x - a.x},${b.y - a.y},0,${angle}deg)`;
      panel.animate([
        {transform: rotate(90), opacity: 0},
        {transform: rotate(34), opacity: 1, offset: .48},
        {transform: rotate(-14), opacity: 1, offset: .78},
        {transform: rotate(0), opacity: 1}
      ], {
        duration: 530, delay: delay + index * 74, fill: 'backwards', easing: 'ease-in-out'
      });
    });
  }

  function replay(container) {
    container.querySelectorAll('.mark').forEach((mark, i) => unfold(mark, (i % 6) * 90));
  }

  document.addEventListener('DOMContentLoaded', () => {
    // Trace the actual plotted curve, including the stepped loan balances.
    document.querySelectorAll('.chart, .ledger svg').forEach(chart => {
      const line = chart.querySelector('.line, .trend');
      chart.querySelector('.dot').style.offsetPath = `path("${line.getAttribute('d')}")`;
    });

    const choices = document.querySelectorAll('button[data-pal], button[data-logo]');
    if (![...choices].some(b => b.dataset.pal === root.dataset.pal)) root.dataset.pal = 'sky';
    const board = document.getElementById('logos');
    const sample = document.getElementById('motion');
    const families = new Map([...document.querySelectorAll('#logos [data-family]')].map(el => [el.dataset.family, el]));
    const marks = document.querySelectorAll('.brand .mark, .tile .mark, .guide .mark, #motion .mark');
    const pauses = document.querySelectorAll('.pause');
    const loops = new Map();
    const change = 1250, hold = 6000, rewind = 450;
    const returnAt = change + hold;
    const foldedAt = returnAt + change;
    const cycle = foldedAt + 1500;
    let frame, timer, stopped = null;
    const visible = new Set();
    const visibility = 'IntersectionObserver' in window && new IntersectionObserver(entries => {
      for (const {target, isIntersecting} of entries) {
        if (isIntersecting) visible.add(target);
        else visible.delete(target);
      }
      wake();
    });

    function draw(loop, progress) {
      if (loop.progress === progress) return;
      loop.progress = progress;
      const eased = progress * progress * (3 - 2 * progress);
      loop.mark.style.setProperty('--animal', `${eased * 100}%`);
      for (const {points, from, to} of loop.panels) {
        for (let i = 0; i < points.length; i++) {
          const point = points.getItem(i);
          point.x = from[i].x + eased * (to[i].x - from[i].x);
          point.y = from[i].y + eased * (to[i].y - from[i].y);
        }
      }
    }

    // Share a frame clock, sleeping until the first logo leaves its hold.
    function tick() {
      if (document.hidden || stopped !== null || reduced.matches || !visible.size) return;
      const now = performance.now();
      let wait = cycle;
      for (const loop of loops.values()) {
        if (!visible.has(loop.mark)) continue;
        const t = (now - loop.start) % cycle;
        if (t >= foldedAt) {
          draw(loop, 0);
          wait = Math.min(wait, cycle - t);
        } else if (t >= change && t < returnAt) {
          draw(loop, 1);
          wait = Math.min(wait, returnAt - t);
        } else {
          draw(loop, t < 0 ? -t / rewind : t < change ? t / change : (foldedAt - t) / change);
          wait = 0;
        }
      }
      if (wait) timer = setTimeout(tick, wait);
      else frame = requestAnimationFrame(tick);
    }

    function stop() {
      clearTimeout(timer);
      cancelAnimationFrame(frame);
    }

    function wake() {
      stop();
      tick();
    }
    document.addEventListener('visibilitychange', wake);

    function syncPause() {
      pauses.forEach(button => {
        const hub = button.classList.contains('hub-pause');
        button.hidden = reduced.matches;
        button.textContent = (stopped === null ? 'Pause ' : 'Resume ') + (hub ? 'motion' : 'logos');
        if (hub) root.classList.toggle('motion-paused', stopped !== null);
      });
    }

    function restart() {
      stop();
      stopped = null;
      syncPause();
      if (!loops.size) return;
      if (reduced.matches) return loops.forEach(loop => draw(loop, 1));
      const start = performance.now() - foldedAt;
      loops.forEach(loop => loop.start = start);
      tick();
    }

    function animateMark(mark) {
      if (reduced.matches || stopped !== null) return;
      const loop = loops.get(mark);
      if (!loop) return unfold(mark);
      // Return smoothly to Fold from the current pose, then play forward immediately.
      loop.start = performance.now() + (loop.progress ?? 1) * rewind;
      wake();
    }

    pauses.forEach(button => button.addEventListener('click', () => {
      if (stopped === null) {
        stopped = performance.now();
        stop();
      } else {
        const elapsed = performance.now() - stopped;
        loops.forEach(loop => loop.start += elapsed);
        stopped = null;
        tick();
      }
      syncPause();
    }));

    function selectFamily(name) {
      stop();
      root.dataset.logo = name;
      const row = families.get(name);
      if (visibility) visibility.disconnect();
      visible.clear();
      loops.clear();
      if (row) marks.forEach(mark => {
        mark.getAnimations({subtree: true}).forEach(animation => animation.cancel());
        mark.classList.remove('morph');
        mark.style.removeProperty('--animal');
        const model = row.querySelector(`[data-mark="${mark.dataset.mark}"]`);
        mark.replaceChildren(...model.cloneNode(true).children);
      });

      function vertices(value) {
        return value.split(' ').map(pair => {
          const [x, y] = pair.split(',').map(Number);
          return {x, y};
        });
      }
      if (name !== 'fauna') return replay(document);
      for (const mark of marks) {
        if (mark.closest('.guide')) continue;
        mark.classList.add('morph');
        const panels = Array.from(mark.querySelectorAll('polygon'), panel => ({
          points: panel.points,
          from: vertices(panel.dataset.from),
          to: Array.from(panel.points, ({x, y}) => ({x, y}))
        }));
        loops.set(mark, {mark, panels});
        if (visibility) visibility.observe(mark);
        else visible.add(mark);
      }
      restart();
    }

    function sync() {
      choices.forEach(button => {
        const key = button.dataset.pal ? 'pal' : 'logo';
        button.setAttribute('aria-pressed', button.dataset[key] === root.dataset[key]);
      });
      params.set('pal', root.dataset.pal);
      params.set('logo', root.dataset.logo);
      history.replaceState(null, '', url);
    }

    choices.forEach(button => button.addEventListener('click', () => {
      if (button.dataset.pal) root.dataset.pal = button.dataset.pal;
      else {
        button.closest('dialog').close();
        selectFamily(button.dataset.logo);
      }
      sync();
    }));
    function open(dialog) {
      dialog.showModal();
      if (dialog === sample) restart();
      else if (stopped === null) replay(dialog);
    }
    document.querySelectorAll('[data-open]').forEach(button => {
      button.addEventListener('click', () => open(document.getElementById(button.dataset.open)));
    });
    document.querySelectorAll('dialog').forEach(dialog => {
      dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
    });
    document.querySelectorAll('.mark').forEach(mark => {
      const item = mark.closest('a, li');
      item.addEventListener('pointerenter', () => animateMark(mark));
      item.addEventListener('focus', () => {
        if (item.matches(':focus-visible')) animateMark(mark);
      });
    });
    document.querySelectorAll('.replay').forEach(button => {
      button.addEventListener('click', () => {
        const dialog = button.closest('dialog');
        if (dialog !== board && loops.size) restart();
        else replay(dialog || document);
      });
    });
    reduced.addEventListener('change', () => {
      if (reduced.matches) document.querySelectorAll('.mark').forEach(mark => {
        mark.getAnimations({subtree: true}).forEach(animation => animation.cancel());
      });
      if (stopped === null) restart();
      else {
        if (reduced.matches) loops.forEach(loop => draw(loop, 1));
        syncPause();
      }
    });
    // Product pages render their own Fauna polygons without the comparison board.
    if (!board) return selectFamily('fauna');
    const logo = params.get('logo');
    selectFamily(families.has(logo) && params.get('view') !== 'motion' ? logo : 'fauna');
    if (params.get('view') === 'logos') open(board);
    if (params.get('view') === 'motion') open(sample);
    params.delete('view');
    sync();
  });
})();

// Product examples never read from or write to the real apps.
const example = document.getElementById('example');
const choices = [...example.querySelectorAll('[data-pick]')];
const results = example.querySelectorAll('[data-result]');
const deck = example.querySelector('.deck');
const tasks = [...example.querySelectorAll('input[type="checkbox"]')];
const motion = example.querySelector('.motion-control');
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const announcements = example.querySelector('[aria-live]');
let timer;
let inView = true;
let paused = false;

function select(choice) {
  choices.forEach(button => button.setAttribute('aria-pressed', button === choice));
  results.forEach(view => {
    const inactive = view.dataset.result !== choice.dataset.pick;
    // The two cards behind the recommendation stay on screen to shuffle into place.
    if (deck) view.setAttribute('aria-hidden', inactive);
    else view.hidden = inactive;
  });
}

function updateProgress() {
  const done = tasks.filter(task => task.checked).length;
  example.querySelector('output').textContent = `${done}/${tasks.length}`;
  example.querySelector('.completed').setAttribute('stroke-dasharray', `${100 * done / tasks.length} 100`);
}

function advance() {
  if (announcements) announcements.setAttribute('aria-live', 'off');
  if (tasks.length) {
    const next = tasks.find(task => !task.checked);
    if (next) next.checked = true;
    else tasks.forEach(task => task.checked = false);
    updateProgress();
  } else {
    const index = choices.findIndex(button => button.getAttribute('aria-pressed') === 'true');
    select(choices[(index + 1) % choices.length]);
  }
  schedule();
}

function schedule(delay = tasks.length ? 1900 : 3400) {
  clearTimeout(timer);
  const still = paused || reduced.matches || document.hidden || !inView;
  example.classList.toggle('still', still);
  // The motion photo plays entirely in CSS.
  if (!still && (choices.length || tasks.length)) timer = setTimeout(advance, delay);
}

function manual() {
  // Give the visitor time to read their result. Only announce user-initiated changes.
  if (announcements) announcements.setAttribute('aria-live', 'polite');
  schedule(7000);
}

choices.forEach(choice => {
  function pick() {
    manual();
    select(choice);
  }
  choice.addEventListener('click', pick);
  if (choice.closest('.screens')) {
    choice.addEventListener('pointerenter', pick);
    choice.addEventListener('focus', pick);
  }
});

if (tasks.length) {
  example.addEventListener('change', () => {
    manual();
    updateProgress();
  });
  updateProgress();
}

motion.hidden = false;
motion.addEventListener('click', () => {
  paused = !paused;
  motion.classList.toggle('paused', paused);
  motion.querySelector('span').textContent = paused ? 'Play' : 'Pause';
  schedule();
});
reduced.addEventListener('change', () => schedule());
document.addEventListener('visibilitychange', () => schedule());
if ('IntersectionObserver' in window) {
  new IntersectionObserver(([entry]) => {
    if (inView === entry.isIntersecting) return;
    inView = entry.isIntersecting;
    schedule();
  }).observe(example);
}
schedule();

const menu = document.querySelector('.menu-button');
const sections = document.getElementById('sections');
menu.hidden = false;
function closeMenu() {
  menu.setAttribute('aria-expanded', 'false');
}
menu.addEventListener('click', () => {
  menu.setAttribute('aria-expanded', menu.getAttribute('aria-expanded') !== 'true');
});
document.addEventListener('click', event => {
  if (!menu.contains(event.target)) closeMenu();
});
document.addEventListener('focusin', event => {
  if (event.target !== menu && !sections.contains(event.target)) closeMenu();
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') {
    closeMenu();
    menu.focus();
  }
});
