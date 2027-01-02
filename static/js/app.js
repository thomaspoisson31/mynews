(function () {
  'use strict';

  function showToast(message, durationMs) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = message;
    el.hidden = false;
    window.clearTimeout(showToast._timer);
    showToast._timer = window.setTimeout(() => {
      el.hidden = true;
    }, durationMs || 4000);
  }

  // Theme toggle (light / dark)
  document.querySelectorAll('.theme-toggle').forEach((btn) => {
    btn.addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme') || 'light';
      const next = current === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      try {
        localStorage.setItem('minijournal-theme', next);
      } catch (e) {}
    });
  });

  // Archive selector (last 7 days)
  const archiveSelect = document.getElementById('archive-select');
  if (archiveSelect) {
    archiveSelect.addEventListener('change', (e) => {
      const date = e.target.value;
      if (date) {
        window.location.href = `/?date=${encodeURIComponent(date)}`;
      }
    });
  }

  // Client-side tag filter chips
  const filterChips = document.querySelectorAll('.filter-chip');
  const allCards = document.querySelectorAll('[data-tag]');
  filterChips.forEach((chip) => {
    chip.addEventListener('click', () => {
      const target = chip.getAttribute('data-filter');
      filterChips.forEach((c) => c.classList.remove('is-active'));
      chip.classList.add('is-active');

      allCards.forEach((card) => {
        const tag = card.getAttribute('data-tag');
        if (target === 'all' || tag === target) {
          card.classList.remove('is-hidden');
        } else {
          card.classList.add('is-hidden');
        }
      });
    });
  });

  // Admin manual refresh button -> POST /api/generate (202 async) + poll /api/generate/status
  async function waitForGeneration(label) {
    const maxAttempts = 80; // ~4 minutes max
    for (let i = 0; i < maxAttempts; i++) {
      await new Promise((r) => window.setTimeout(r, 3000));
      const resp = await fetch('/api/generate/status', {
        headers: { 'Accept': 'application/json' },
      });
      if (!resp.ok) {
        continue;
      }
      const state = await resp.json().catch(() => ({}));
      if (state.status === 'running') {
        if (state.step) {
          if (label) label.textContent = state.step;
          showToast(state.step, 5000);
        }
        continue;
      }
      if (state.status === 'done') {
        return state.result || {};
      }
      if (state.status === 'error') {
        throw new Error(state.error || 'Erreur pendant la génération.');
      }
    }
    throw new Error('Délai dépassé : la génération prend trop de temps.');
  }

  async function triggerRefresh(btn) {
    const spinner = btn.querySelector('.refresh-spinner');
    const label = btn.querySelector('.refresh-label');
    btn.disabled = true;
    if (spinner) spinner.hidden = false;
    if (label) label.textContent = 'Lancement...';
    showToast('Génération lancée en arrière-plan…', 6000);

    try {
      const resp = await fetch('/api/generate', {
        method: 'POST',
        headers: { 'Accept': 'application/json' },
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Erreur HTTP ${resp.status}`);
      }
      const result = resp.status === 202 ? await waitForGeneration(label) : data;
      const details = [`${result.articles_count || '?'} articles`];
      if (result.duration_s) {
        details.push(`${Math.round(result.duration_s)} s`);
      }
      if (result.tokens_estimated) {
        details.push(`~${Number(result.tokens_estimated).toLocaleString('fr-FR')} tokens`);
      }
      showToast(`Nouvelle édition prête (${details.join(' · ')}) !`, 3500);
      window.setTimeout(() => {
        window.location.href = '/';
      }, 1400);
    } catch (err) {
      showToast(`Échec : ${err.message}`, 7000);
      btn.disabled = false;
      if (spinner) spinner.hidden = true;
      if (label) label.textContent = '↻ Rafraîchir';
    }
  }

  const refreshBtn = document.getElementById('refresh-btn');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => triggerRefresh(refreshBtn));
  }

  document.querySelectorAll('[data-trigger-refresh]').forEach((btn) => {
    btn.addEventListener('click', () => triggerRefresh(btn));
  });

  // Bookmark ("À lire plus tard") toggle -> POST /api/bookmarks/toggle
  function updateBookmarkNavCount(count) {
    const badge = document.getElementById('nav-bookmarks-count');
    if (!badge) return;
    badge.textContent = String(count);
    if (document.getElementById('bookmarks-page-title')) {
      badge.hidden = false;
    } else {
      badge.hidden = count <= 0;
    }
  }

  document.querySelectorAll('.bookmark-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      let payload = null;
      try {
        payload = JSON.parse(btn.getAttribute('data-bookmark') || '{}');
      } catch (e) {
        showToast('Impossible de lire les données de cet article.', 4000);
        return;
      }
      const svg = btn.querySelector('svg');
      btn.disabled = true;

      try {
        const resp = await fetch('/api/bookmarks/toggle', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
          },
          body: JSON.stringify(payload),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          throw new Error(data.detail || `Erreur HTTP ${resp.status}`);
        }
        const saved = Boolean(data.saved);
        btn.classList.toggle('is-saved', saved);
        btn.setAttribute('aria-pressed', saved ? 'true' : 'false');
        const label = saved ? 'Retirer de À lire plus tard' : 'Ajouter à À lire plus tard';
        btn.setAttribute('title', label);
        btn.setAttribute('aria-label', label);
        if (svg) svg.setAttribute('fill', saved ? 'currentColor' : 'none');

        if (typeof data.count === 'number') {
          updateBookmarkNavCount(data.count);
        }

        if (!saved && btn.getAttribute('data-remove-on-unsave') === 'true') {
          const card = btn.closest('[data-bookmark-card]');
          if (card) {
            card.remove();
          }
          const grid = document.getElementById('bookmarks-grid');
          if (grid && grid.children.length === 0) {
            window.location.reload();
          }
        }

        showToast(
          saved ? 'Ajouté à « À lire plus tard ».' : 'Retiré de « À lire plus tard ».',
          2500
        );
      } catch (err) {
        showToast(`Erreur : ${err.message}`, 5000);
      } finally {
        btn.disabled = false;
      }
    });
  });
})();
