/* Minecraft Saves Backup Manager — Frontend Logic */

const toastEl = document.getElementById('toast');
const refreshBtn = document.getElementById('refreshBtn');
const modalBackdrop = document.getElementById('modalBackdrop');
const modalTitle = document.getElementById('modalTitle');
const modalDesc = document.getElementById('modalDesc');
const modalBody = document.getElementById('modalBody');
const modalConfirm = document.getElementById('modalConfirm');
const modalCancel = document.getElementById('modalCancel');

const ICONS = {
  ok: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
  error: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg>',
  info: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/></svg>',
  pin: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>',
  lock: '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>',
};

function showToast(msg, type = 'info') {
  const kind = type === 'error' ? 'error' : type === 'ok' ? 'ok' : 'info';
  toastEl.innerHTML = `<span class="toast-icon">${ICONS[kind]}</span><span class="toast-msg">${escapeHtml(msg)}</span>`;
  toastEl.className = 'toast' + (kind === 'error' ? ' is-error' : kind === 'ok' ? ' is-ok' : '');
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => toastEl.classList.add('hidden'), 3500);
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

/* Safe value for inline onclick="fn('…')" — JS-escapes first, then HTML-escapes. */
function jsStr(s) {
  return escapeHtml(String(s ?? '').replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/\n/g, '\\n').replace(/\r/g, '\\r'));
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  });
  const data = await res.json();
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

/* ---------- Sliding segmented tabs (click + keyboard) ---------- */
const tabBtns = Array.from(document.querySelectorAll('.seg-btn'));
const segIndicator = document.getElementById('segIndicator');

function positionIndicator(btn) {
  if (!btn || !segIndicator) return;
  segIndicator.style.width = `${btn.offsetWidth}px`;
  segIndicator.style.transform = `translateX(${btn.offsetLeft}px)`;
}

function switchTab(name) {
  tabBtns.forEach((b) => {
    const active = b.dataset.tab === name;
    b.classList.toggle('active', active);
    b.setAttribute('aria-selected', String(active));
    b.tabIndex = active ? 0 : -1;
    if (active) positionIndicator(b);
  });
  document.querySelectorAll('.tab-panel').forEach((p) => {
    p.classList.toggle('active', p.id === `tab-${name}`);
  });
}

tabBtns.forEach((btn) => btn.addEventListener('click', () => switchTab(btn.dataset.tab)));

document.getElementById('tablist')?.addEventListener('keydown', (e) => {
  const idx = tabBtns.indexOf(document.activeElement);
  if (idx === -1) return;
  let next = null;
  if (e.key === 'ArrowRight') next = (idx + 1) % tabBtns.length;
  else if (e.key === 'ArrowLeft') next = (idx - 1 + tabBtns.length) % tabBtns.length;
  else if (e.key === 'Home') next = 0;
  else if (e.key === 'End') next = tabBtns.length - 1;
  if (next === null) return;
  e.preventDefault();
  switchTab(tabBtns[next].dataset.tab);
  tabBtns[next].focus();
});

window.addEventListener('resize', () => positionIndicator(document.querySelector('.seg-btn.active')));

/* ---------- In-page glass modal (focus-trapped) ---------- */
let activeModalResolve = null;
let lastFocusedEl = null;

function openModal({ title, desc, bodyHtml = '', confirmText = 'Confirm', danger = false }) {
  lastFocusedEl = document.activeElement;
  modalTitle.textContent = title;
  modalDesc.textContent = desc;
  modalBody.innerHTML = bodyHtml;
  modalConfirm.textContent = confirmText;
  modalConfirm.className = danger ? 'btn btn-danger-solid' : 'btn btn-primary';
  modalBackdrop.classList.remove('hidden');
  const firstInput = modalBody.querySelector('input, select');
  setTimeout(() => (firstInput || modalConfirm).focus(), 50);
  return new Promise((resolve) => { activeModalResolve = resolve; });
}

function closeModal(result) {
  modalBackdrop.classList.add('hidden');
  if (activeModalResolve) {
    activeModalResolve(result);
    activeModalResolve = null;
  }
  if (lastFocusedEl && typeof lastFocusedEl.focus === 'function') {
    try { lastFocusedEl.focus(); } catch { /* element may be gone after re-render */ }
  }
  lastFocusedEl = null;
}

modalCancel.addEventListener('click', () => closeModal(false));
modalConfirm.addEventListener('click', () => closeModal(true));
modalBackdrop.addEventListener('click', (e) => { if (e.target === modalBackdrop) closeModal(false); });

window.addEventListener('keydown', (e) => {
  if (modalBackdrop.classList.contains('hidden')) return;
  if (e.key === 'Escape') { closeModal(false); return; }
  if (e.key !== 'Tab') return;
  const focusable = Array.from(modalBackdrop.querySelectorAll('button:not([disabled]), input:not([disabled]), select, [tabindex]:not([tabindex="-1"])'))
    .filter((el) => el.offsetParent !== null || el === document.activeElement);
  if (!focusable.length) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
});

/* ---------- Shared render helpers ---------- */
function emptyState(title, text, actionHtml = '') {
  return `<div class="empty-state"><strong>${title}</strong><span>${text}</span>${actionHtml}</div>`;
}

function itemList(items) {
  return items.map((i) => `<span class="mono">${escapeHtml(i.id)}</span> ×${i.count}`).join(' · ');
}

function formatDate(value) {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

/* Signature visual: explored-region map, shaded from the explored core outward. */
function renderRegionMap(coords) {
  if (!coords || !coords.length) return '';
  const xs = coords.map((c) => c[0]);
  const zs = coords.map((c) => c[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minZ = Math.min(...zs), maxZ = Math.max(...zs);
  const w = maxX - minX + 1;
  const h = maxZ - minZ + 1;
  const cell = 10;
  const cx = (minX + maxX) / 2, cz = (minZ + maxZ) / 2;
  let maxDist = 0;
  for (const [x, z] of coords) maxDist = Math.max(maxDist, Math.hypot(x - cx, z - cz));

  const explored = new Set(coords.map(([x, z]) => `${x},${z}`));
  let dots = '';
  if (w * h <= 600) {
    for (let x = minX; x <= maxX; x++) {
      for (let z = minZ; z <= maxZ; z++) {
        if (!explored.has(`${x},${z}`)) {
          dots += `<circle cx="${(x - minX) * cell + cell / 2}" cy="${(z - minZ) * cell + cell / 2}" r="1.3" fill="rgba(255,255,255,0.09)"/>`;
        }
      }
    }
  }
  const rects = coords.map(([x, z]) => {
    const t = maxDist === 0 ? 1 : 1 - Math.hypot(x - cx, z - cz) / maxDist;
    const opacity = (0.38 + 0.62 * t).toFixed(2);
    return `<rect x="${(x - minX) * cell + 1}" y="${(z - minZ) * cell + 1}" width="${cell - 2}" height="${cell - 2}" rx="2.5" fill="rgba(62,207,142,${opacity})"><title>Region ${x}, ${z}</title></rect>`;
  }).join('');

  const axis = `x ${minX} to ${maxX} · z ${minZ} to ${maxZ}`;
  return `
    <div>
      <div class="region-head">
        <span class="meta-label">Explored Overworld</span>
        <span class="region-meta tabular">${coords.length} region${coords.length === 1 ? '' : 's'}</span>
      </div>
      <div class="region-map-wrap">
        <svg class="region-map" viewBox="0 0 ${w * cell} ${h * cell}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Map of ${coords.length} explored Overworld regions">${dots}${rects}</svg>
      </div>
      <div class="region-axis mono tabular">${escapeHtml(axis)}</div>
    </div>
  `;
}

async function runDiff() {
  const a = document.getElementById('diffA')?.value;
  const b = document.getElementById('diffB')?.value;
  const out = document.getElementById('diffResult');
  if (!a || !b || !out) return;
  try {
    const res = await api(`/api/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
    const d = res.deltas || {};
    const fmtDelta = (n) => (n > 0 ? `+${n}` : `${n}`);
    const cls = (n) => (n > 0 ? 'diff-pos' : n < 0 ? 'diff-neg' : 'diff-zero');
    const mins = Math.round((d.play_time_ticks || 0) / 1200);
    const sizeDelta = Math.round((d.size_mb ?? 0) * 10) / 10;
    const rows = [
      ['Playtime', `${fmtDelta(mins)} min`, cls(mins)],
      ['Days survived', fmtDelta(d.minecraft_days ?? 0), cls(d.minecraft_days ?? 0)],
      ['Deaths', fmtDelta(d.deaths ?? 0), cls(d.deaths ?? 0)],
      ['Mob kills', fmtDelta(d.mob_kills ?? 0), cls(d.mob_kills ?? 0)],
      ['Blocks mined', fmtDelta(d.blocks_mined ?? 0), cls(d.blocks_mined ?? 0)],
      ['Advancements', fmtDelta(d.advancements ?? 0), cls(d.advancements ?? 0)],
      ['Regions (Overworld / Nether / End)', `${fmtDelta(d.regions_overworld ?? 0)} / ${fmtDelta(d.regions_nether ?? 0)} / ${fmtDelta(d.regions_end ?? 0)}`, 'diff-zero'],
      ['Size', `${fmtDelta(sizeDelta)} MB`, cls(sizeDelta)],
    ];
    out.innerHTML = `
      <table class="diff-table">
        <tbody>
          ${rows.map(([label, value, c]) => `<tr><th scope="row">${label}</th><td class="${c}">${escapeHtml(value)}</td></tr>`).join('')}
        </tbody>
      </table>
    `;
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function openFolder(kind) {
  try {
    await api('/api/system/open-folder', { method: 'POST', body: JSON.stringify({ kind }) });
  } catch (err) {
    showToast(err.message, 'error');
  }
}

function renderWorldCard(w, backups = [], index = 0) {
  const lvl = w.level || {};
  const stats = w.stats || {};
  const adv = w.advancements || {};
  const reg = w.regions || {};
  const iconSrc = w.has_icon
    ? `/api/worlds/${encodeURIComponent(w.source)}/${encodeURIComponent(w.name)}/icon`
    : '';
  const inv = (lvl.inventory_preview || []).slice(0, 6);
  const topMined = (stats.top_mined || []).slice(0, 4);

  const matching = backups.filter((b) => b.world_name === w.name);
  const latestBackup = matching[0];
  const lastPlayedMs = Number(lvl.last_played_ms || 0);
  const latestBackupMs = latestBackup ? Date.parse(latestBackup.created_at) : 0;
  const isBackedUp = latestBackup && latestBackupMs >= lastPlayedMs;
  const backedUpDate = latestBackup
    ? new Date(latestBackup.created_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
    : '';

  const statsData = [
    ['Playtime', escapeHtml(stats.play_time || '—')],
    ['Days', lvl.minecraft_days ?? '—'],
    ['Advancements', adv.completed_count ?? 0],
    ['Deaths', stats.deaths ?? 0],
    ['Mob kills', stats.mob_kills ?? 0],
    ['Regions (O / N / E)', `${reg.overworld ?? 0} / ${reg.nether ?? 0} / ${reg.end ?? 0}`],
  ];

  const coordsText = lvl.player_pos
    ? `${lvl.player_pos.join(', ')}${lvl.player_xp_level != null ? ` · Level ${lvl.player_xp_level}` : ''}`
    : 'Position unavailable';

  return `
    <article class="world-card" style="animation-delay:${Math.min(index * 45, 270)}ms">
      <div class="world-head">
        ${iconSrc
          ? `<img class="world-icon" src="${iconSrc}" alt="" />`
          : `<div class="world-icon world-icon-fallback" aria-hidden="true">${escapeHtml((w.name || '?').trim().charAt(0).toUpperCase() || '?')}</div>`}
        <div class="world-main">
          <div class="world-title-row">
            <h3 class="world-name">${escapeHtml(w.name)}</h3>
            <span class="badge">${w.source === 'repo' ? 'Repository' : 'Live saves'}</span>
          </div>
          <p class="world-sub tabular">${escapeHtml(lvl.version || 'Unknown')} · ${escapeHtml(lvl.game_mode || '?')} · ${escapeHtml(lvl.difficulty || '?')} · ${w.size_mb} MB</p>
          <p class="world-status" title="${isBackedUp ? 'Latest play state is backed up' : 'No compressed backup newer than last play'}">
            <span class="status-dot ${isBackedUp ? 'is-ok' : 'is-pending'}" aria-hidden="true"></span>
            <span>${isBackedUp ? `Backed up ${backedUpDate}` : 'Not backed up yet'}</span>
            ${w.locked ? `<span class="status-lock">${ICONS.lock}Open in Minecraft</span>` : ''}
          </p>
        </div>
      </div>

      <dl class="stats-grid">
        ${statsData.map(([label, value]) => `<div class="stat-item"><dt>${label}</dt><dd>${value}</dd></div>`).join('')}
      </dl>

      ${inv.length ? `
        <div>
          <span class="meta-label">Inventory preview</span>
          <p class="meta-values">${itemList(inv)}</p>
        </div>
      ` : ''}

      ${topMined.length ? `
        <div>
          <span class="meta-label">Top mined</span>
          <p class="meta-values">${topMined.map((m) => `<span class="mono">${escapeHtml(m.id)}</span> (${m.count})`).join(' · ')}</p>
        </div>
      ` : ''}

      ${renderRegionMap(w.region_coords?.overworld)}

      <div class="world-foot">
        <span class="world-coords mono tabular" title="${escapeHtml(coordsText)}">${ICONS.pin}${escapeHtml(coordsText)}</span>
        <div class="row-actions">
          ${w.source === 'repo' ? `<button class="btn btn-secondary btn-sm" onclick="restoreRepoWorld('${jsStr(w.name)}')">Restore</button>` : ''}
          <button class="btn btn-primary btn-sm" onclick="backupWorld('${jsStr(w.source)}', '${jsStr(w.name)}')">Back up .zip</button>
        </div>
      </div>
    </article>
  `;
}

/* ---------- Actions ---------- */
async function backupWorld(source, name) {
  const ok = await openModal({
    title: `Back up ${name}`,
    desc: 'Creates a compressed .zip in backups/ (skips lock and temporary files).',
    bodyHtml: `<label class="field"><span class="field-label">Note</span><input type="text" id="backupNoteInput" placeholder="e.g. Before the Ender Dragon fight" autocomplete="off" /><span class="field-hint">Optional — shown next to the archive in Backups.</span></label>`,
    confirmText: 'Create backup',
  });
  if (!ok) return;
  const note = document.getElementById('backupNoteInput')?.value || '';
  try {
    const { job_id: jobId } = await api('/api/jobs/backup', {
      method: 'POST',
      body: JSON.stringify({ source, world_name: name, note }),
    });
    showToast(`Backing up ${name}…`);
    await waitForBackupJob(jobId, name);
    showToast(`Backup created for ${name}.`, 'ok');
    await loadAll();
    switchTab('backups');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function waitForBackupJob(jobId, worldName) {
  const deadline = Date.now() + 30 * 60 * 1000;
  for (;;) {
    const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    if (job.status === 'done') return job.result;
    if (job.status === 'error') throw new Error(job.error || 'Backup failed.');
    const total = job.total_files || 0;
    const done = job.files_done || 0;
    showToast(total
      ? `Backing up ${worldName}… ${Math.round((done / total) * 100)}% (${done}/${total} files)`
      : `Backing up ${worldName}…`);
    if (Date.now() > deadline) {
      throw new Error('Backup is taking very long — check the Backups tab in a few minutes; it may still finish.');
    }
    await new Promise((r) => setTimeout(r, 1200));
  }
}

async function restoreRepoWorld(worldName) {
  const ok = await openModal({
    title: `Restore ${worldName}`,
    desc: `Copy "${worldName}" directly from this repository into your Minecraft saves folder.`,
    bodyHtml: `
      <label class="field"><span class="field-label">Target folder name</span><input type="text" id="restoreRepoName" value="${escapeHtml(worldName)}" autocomplete="off" /></label>
      <label class="switch switch-row"><input type="checkbox" id="restoreRepoSafety" checked /><span class="switch-track" aria-hidden="true"></span><span>Auto safety backup if folder exists</span></label>
    `,
    confirmText: 'Restore to Minecraft',
  });
  if (!ok) return;
  const target = document.getElementById('restoreRepoName')?.value.trim();
  const safety = !!document.getElementById('restoreRepoSafety')?.checked;
  if (!target) return;
  try {
    showToast(`Restoring ${worldName}…`);
    const res = await api('/api/worlds/restore', {
      method: 'POST',
      body: JSON.stringify({ world_name: worldName, target_name: target, safety_backup: safety }),
    });
    showToast(`Restored to ${res.restored_to}`, 'ok');
    await loadAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function restoreBackup(archiveFile, worldName) {
  const ok = await openModal({
    title: 'Restore backup',
    desc: `Extract ${archiveFile} into your Minecraft saves folder.`,
    bodyHtml: `
      <label class="field"><span class="field-label">Target folder name</span><input type="text" id="restoreNameInput" value="${escapeHtml(worldName)}" autocomplete="off" /></label>
      <label class="switch switch-row"><input type="checkbox" id="restoreSafety" checked /><span class="switch-track" aria-hidden="true"></span><span>Auto safety backup if folder exists</span></label>
    `,
    confirmText: 'Restore world',
  });
  if (!ok) return;
  const target = document.getElementById('restoreNameInput')?.value.trim();
  const safety = !!document.getElementById('restoreSafety')?.checked;
  if (!target) return;
  try {
    showToast(`Restoring ${archiveFile}…`);
    const res = await api('/api/backups/restore', {
      method: 'POST',
      body: JSON.stringify({ archive_file: archiveFile, target_name: target, safety_backup: safety }),
    });
    showToast(`Restored to ${res.restored_to}`, 'ok');
    await loadAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function verifyBackup(archiveFile) {
  try {
    showToast(`Verifying ${archiveFile}…`);
    const res = await api(`/api/backups/verify/${encodeURIComponent(archiveFile)}`);
    if (res.valid) showToast(`Integrity OK — ${res.entry_count} files verified.`, 'ok');
    else showToast(`Corrupt entry: ${res.corrupt_entry}`, 'error');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function uploadRelease(archiveFile) {
  const ok = await openModal({
    title: 'Upload to GitHub Releases',
    desc: `Publish ${archiveFile} as a release asset on GitHub using your signed-in gh CLI.`,
    confirmText: 'Upload release',
  });
  if (!ok) return;
  try {
    showToast(`Uploading ${archiveFile}…`);
    const res = await api('/api/backups/upload-release', {
      method: 'POST',
      body: JSON.stringify({ archive_file: archiveFile }),
    });
    showToast(`Uploaded as ${res.tag}`, 'ok');
    await loadAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function deleteBackup(archiveFile) {
  const ok = await openModal({
    title: 'Delete backup archive',
    desc: `Permanently delete ${archiveFile} from backups/? Your Git history will not be affected.`,
    confirmText: 'Delete',
    danger: true,
  });
  if (!ok) return;
  try {
    await api('/api/backups/delete', {
      method: 'POST',
      body: JSON.stringify({ archive_file: archiveFile }),
    });
    showToast(`Deleted ${archiveFile}`, 'ok');
    await loadAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function restoreGitCommit(commitHash, message) {
  let detected = ['My New World', 'Old World (Gear Lost)'];
  try {
    const res = await api(`/api/git/worlds/${encodeURIComponent(commitHash)}`);
    if (res.worlds && res.worlds.length) detected = res.worlds;
  } catch { /* fall back to the known repo worlds */ }
  const ok = await openModal({
    title: `Load commit ${commitHash}`,
    desc: `Stream "${message}" into your Minecraft saves folder without changing your Git branch.`,
    bodyHtml: `
      <label class="field"><span class="field-label">World folder in commit</span>
        <select id="gitWorldSelect">
          ${detected.map((w) => `<option value="${escapeHtml(w)}">${escapeHtml(w)}</option>`).join('')}
        </select>
      </label>
      <label class="field"><span class="field-label">Restore as folder name</span>
        <input type="text" id="gitTargetName" value="${escapeHtml(detected[0])} (${escapeHtml(commitHash)})" autocomplete="off" />
      </label>
      <label class="switch switch-row"><input type="checkbox" id="gitRestoreSafety" checked /><span class="switch-track" aria-hidden="true"></span><span>Auto safety backup if folder exists</span></label>
    `,
    confirmText: 'Load into Minecraft',
  });
  if (!ok) return;
  const worldName = document.getElementById('gitWorldSelect')?.value || 'My New World';
  const targetName = document.getElementById('gitTargetName')?.value.trim() || `${worldName} (${commitHash})`;
  const safety = !!document.getElementById('gitRestoreSafety')?.checked;
  try {
    showToast(`Extracting ${commitHash}…`);
    const res = await api('/api/git/restore', {
      method: 'POST',
      body: JSON.stringify({ commit_hash: commitHash, world_name: worldName, target_name: targetName, safety_backup: safety }),
    });
    showToast(`Loaded into ${res.restored_to}`, 'ok');
    await loadAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

/* ---------- Data loader (progressive: each section renders as its data arrives) ---------- */
let cachedWorlds = [];
let _status = null;
let _worldsData = null;
let _backupsData = null;

function retryButtonHtml() {
  return '<button type="button" class="btn btn-secondary btn-sm" onclick="loadAll()">Retry</button>';
}

function renderMetrics() {
  if (!_status) return;
  const status = _status;
  document.getElementById('gitSize').textContent = `${status.git_size_mb} MB`;
  document.getElementById('backupsSize').textContent = `${status.backups_size_mb} MB`;
  if (_backupsData) {
    document.getElementById('backupsCount').textContent = `${_backupsData.backups.length} archive${_backupsData.backups.length === 1 ? '' : 's'}`;
  }
  document.getElementById('autoStatus').textContent = status.autobackup.enabled ? 'Active' : 'Off';
  document.getElementById('autoSub').textContent = status.autobackup.enabled
    ? `Every ${status.autobackup.interval_minutes}m · keep ${status.autobackup.max_backups || 'all'}`
    : 'Manual mode';
  document.getElementById('mcState').textContent = status.mc_saves_exists ? 'Connected' : 'Not found';
  const mcPathEl = document.getElementById('mcPath');
  mcPathEl.textContent = status.mc_saves_dir;
  mcPathEl.title = status.mc_saves_dir;
}

function renderWorlds() {
  if (!_worldsData) return;
  const allWorlds = [..._worldsData.live, ..._worldsData.repo];
  cachedWorlds = allWorlds;
  const worldsGrid = document.getElementById('worldsGrid');
  worldsGrid.setAttribute('aria-busy', 'false');
  worldsGrid.innerHTML = allWorlds.length
    ? allWorlds.map((w, idx) => renderWorldCard(w, _backupsData?.backups || [], idx)).join('')
    : emptyState('No worlds found', 'Add a world folder to this repository or your Minecraft saves folder, then refresh.', retryButtonHtml());
}

function renderSchedule() {
  if (!_status || !_worldsData) return;
  const status = _status;
  const autoSel = document.getElementById('autoWorld');
  autoSel.innerHTML = cachedWorlds.map((w) => {
    const val = `${w.source}|${w.name}`;
    const cur = `${status.autobackup.source}|${status.autobackup.world_name}`;
    const sourceLabel = w.source === 'repo' ? 'Repository' : 'Live saves';
    return `<option value="${escapeHtml(val)}" ${val === cur ? 'selected' : ''}>${escapeHtml(w.name)} · ${sourceLabel}</option>`;
  }).join('');
  document.getElementById('autoEnabled').checked = !!status.autobackup.enabled;
  document.getElementById('autoInterval').value = status.autobackup.interval_minutes || 30;
  document.getElementById('autoMaxBackups').value = status.autobackup.max_backups ?? 10;
  const savesIn = document.getElementById('savesDirInput');
  const cloudIn = document.getElementById('cloudSyncInput');
  if (savesIn && !savesIn.value) savesIn.value = status.autobackup.saves_dir || '';
  if (cloudIn && !cloudIn.value) cloudIn.value = status.cloud_sync_dir || '';
}

function renderBackupsSection() {
  if (!_backupsData) return;
  const backups = _backupsData.backups;
  const backupsList = document.getElementById('backupsList');
  backupsList.setAttribute('aria-busy', 'false');
  backupsList.innerHTML = backups.length
    ? backups.map((b) => {
        const st = b.analysis?.stats || {};
        const lv = b.analysis?.level || {};
        return `
            <div class="list-row">
              <div class="list-main">
                <div class="list-title">
                  <span class="list-name">${escapeHtml(b.world_name)}</span>
                  <span class="badge tabular">${b.archive_size_mb} MB</span>
                  ${b.github_release ? `<span class="badge badge-accent">${escapeHtml(b.github_release)}</span>` : ''}
                </div>
                <div class="list-meta tabular">${escapeHtml(b.archive_file)} · ${escapeHtml(formatDate(b.created_at))}${b.note ? ` · “${escapeHtml(b.note)}”` : ''}</div>
                <div class="list-meta tabular">Playtime ${escapeHtml(st.play_time || '—')} · Day ${lv.minecraft_days ?? '—'} · ${st.deaths ?? 0} deaths</div>
              </div>
              <div class="row-actions">
                <a class="btn btn-secondary btn-sm" href="/api/backups/download/${encodeURIComponent(b.archive_file)}">Download</a>
                <button class="btn btn-primary btn-sm" onclick="restoreBackup('${jsStr(b.archive_file)}', '${jsStr(b.world_name)}')">Restore</button>
                <button class="btn btn-ghost btn-sm" onclick="verifyBackup('${jsStr(b.archive_file)}')">Verify</button>
                <button class="btn btn-ghost btn-sm" title="Upload to GitHub Releases" aria-label="Upload ${escapeHtml(b.archive_file)} to GitHub Releases" onclick="uploadRelease('${jsStr(b.archive_file)}')">Upload</button>
                <button class="btn btn-danger btn-sm" onclick="deleteBackup('${jsStr(b.archive_file)}')">Delete</button>
              </div>
            </div>
          `;
      }).join('')
    : emptyState('No backups yet', 'Back up any world from the Overview tab to create a compressed .zip here.', '<button type="button" class="btn btn-secondary btn-sm" onclick="switchTab(\'overview\')">Go to Overview</button>');

  const diffA = document.getElementById('diffA');
  const diffB = document.getElementById('diffB');
  if (diffA && diffB) {
    const opts = backups.map((b) => `<option value="${escapeHtml(b.id)}">${escapeHtml(b.world_name)} · ${escapeHtml(b.archive_size_mb)} MB · ${escapeHtml(formatDate(b.created_at))}</option>`).join('');
    diffA.innerHTML = opts;
    diffB.innerHTML = opts;
    if (backups.length >= 2) diffA.selectedIndex = 1;
  }
}

function renderEaglerSection(ecItems) {
  const ecEl = document.getElementById('eaglercraftList');
  if (!ecEl) return;
  ecEl.setAttribute('aria-busy', 'false');
  ecEl.innerHTML = ecItems.length
    ? ecItems.map((item) => {
        const lv = item.analysis?.level || {};
        const reg = item.analysis?.regions || {};
        const inv = (lv.inventory_preview || []).slice(0, 8);
        const spawn = Array.isArray(lv.spawn) ? lv.spawn.join(', ') : '—';
        const diffTxt = item.size_diff_mb != null ? ` (${item.size_diff_mb > 0 ? '+' : ''}${item.size_diff_mb} MB)` : '';
        const sizeText = `${item.epk_size_mb ?? '—'} MB .epk vs ${item.zip_size_mb ?? '—'} MB .zip${diffTxt}`;
        const details = [
          ['Engine', escapeHtml(lv.version || 'Eaglercraft 1.8.x'), ''],
          ['Seed', escapeHtml(lv.seed || '—'), 'mono'],
          ['Mode', `${escapeHtml(lv.game_mode || 'Survival')} · ${escapeHtml(lv.difficulty || 'Normal')}`, ''],
          ['Spawn', escapeHtml(spawn), 'mono'],
          ['Day', lv.minecraft_days ?? '—', ''],
          ['XP level', lv.player_xp_level ?? 0, ''],
          ['Health', lv.player_health ?? '—', ''],
          ['Position', lv.player_pos ? lv.player_pos.join(', ') : '—', 'mono'],
          ['Overworld regions', reg.overworld ?? 0, ''],
          ['Size', escapeHtml(sizeText), ''],
        ];
        return `
              <div class="list-row ec-row">
                <div class="ec-head">
                  <div class="list-title">
                    <span class="ec-filename mono">${escapeHtml(item.epk_file || item.file || '—')}${item.epk_file && item.file ? ` / ${escapeHtml(item.file)}` : ''}</span>
                    ${item.zip_size_mb != null ? `<span class="badge tabular">${item.zip_size_mb} MB .zip</span>` : ''}
                    ${item.epk_file ? `<span class="badge tabular">${item.epk_size_mb} MB .epk</span>` : ''}
                    ${item.epk_version ? `<span class="badge badge-accent">${escapeHtml(item.epk_version)}</span>` : ''}
                  </div>
                  <div class="row-actions">
                    ${item.file ? `<a class="btn btn-secondary btn-sm" href="/api/eaglercraft/download/${encodeURIComponent(item.file)}">Download .zip</a>` : ''}
                    ${item.epk_file ? `<a class="btn btn-primary btn-sm" href="/api/eaglercraft/download/${encodeURIComponent(item.epk_file)}">Download .epk</a>` : ''}
                  </div>
                </div>
                <dl class="ec-grid">
                  ${details.map(([label, value, cls]) => `<div><dt>${label}</dt><dd class="${cls}">${value}</dd></div>`).join('')}
                </dl>
                ${inv.length ? `<div><span class="meta-label">Inventory preview</span><p class="meta-values">${itemList(inv)}</p></div>` : ''}
              </div>
            `;
      }).join('')
    : emptyState('No Eaglercraft backups', 'Exports from lemon-web.net placed in eaglercraft_backups/ will appear here.');
}

function renderGitSection(commits) {
  const gitHistoryEl = document.getElementById('gitHistory');
  if (!gitHistoryEl) return;
  gitHistoryEl.setAttribute('aria-busy', 'false');
  gitHistoryEl.innerHTML = commits.length
    ? commits.map((c) => `
          <div class="list-row">
            <div class="git-main">
              <code class="git-hash mono">${escapeHtml(c.hash)}</code>
              <span class="git-msg">${escapeHtml(c.message)}</span>
            </div>
            <div class="row-actions">
              <span class="list-meta tabular">${escapeHtml(c.date)}</span>
              <button class="btn btn-ghost btn-sm" onclick="restoreGitCommit('${jsStr(c.hash)}', '${jsStr(c.message)}')">Restore</button>
            </div>
          </div>
        `).join('')
    : emptyState('No Git history found', 'Commits on main will appear here once this repository has history.');

  const gitHint = document.getElementById('gitHint');
  if (gitHint) {
    gitHint.textContent = commits.length
      ? `${commits.length} commit${commits.length === 1 ? '' : 's'} on main — restore any without switching branches`
      : 'Restore any commit without switching branches';
  }
}

async function _loadStatus() {
  _status = await api('/api/status');
  renderMetrics();
  renderSchedule();
}

async function _loadWorlds() {
  try {
    _worldsData = await api('/api/worlds');
    renderWorlds();
    renderSchedule();
  } catch (err) {
    if (!_worldsData) {
      const worldsGrid = document.getElementById('worldsGrid');
      worldsGrid.setAttribute('aria-busy', 'false');
      worldsGrid.innerHTML = emptyState('Couldn’t load your worlds', 'The dashboard server didn’t respond. Check that it is running, then try again.', retryButtonHtml());
    }
    throw err;
  }
}

async function _loadBackups() {
  try {
    _backupsData = await api('/api/backups');
    renderBackupsSection();
    renderWorlds();
    renderMetrics();
  } catch (err) {
    if (!_backupsData) {
      const backupsList = document.getElementById('backupsList');
      backupsList.setAttribute('aria-busy', 'false');
      backupsList.innerHTML = emptyState('Couldn’t load backups', 'The archive list could not be loaded.', retryButtonHtml());
    }
    throw err;
  }
}

async function _loadEagler() {
  try {
    const ec = await api('/api/eaglercraft');
    renderEaglerSection(ec.backups || []);
  } catch (err) {
    const ecEl = document.getElementById('eaglercraftList');
    if (ecEl && ecEl.querySelector('.sk')) {
      ecEl.setAttribute('aria-busy', 'false');
      ecEl.innerHTML = emptyState('Couldn’t load Eaglercraft backups', 'The eaglercraft_backups/ folder could not be scanned.', retryButtonHtml());
    }
    throw err;
  }
}

async function _loadGit() {
  try {
    const git = await api('/api/git/history');
    renderGitSection(git.commits || []);
  } catch (err) {
    const gitEl = document.getElementById('gitHistory');
    if (gitEl && gitEl.querySelector('.sk')) {
      gitEl.setAttribute('aria-busy', 'false');
      gitEl.innerHTML = emptyState('Couldn’t load Git history', 'git log could not be read.', retryButtonHtml());
    }
    throw err;
  }
}

async function loadAll() {
  refreshBtn.classList.add('spinning');
  try {
    const results = await Promise.allSettled([_loadStatus(), _loadWorlds(), _loadBackups(), _loadEagler(), _loadGit()]);
    const failed = results.find((r) => r.status === 'rejected');
    if (failed) {
      showToast(failed.reason?.message || 'Some dashboard data could not be loaded.', 'error');
    }
  } finally {
    refreshBtn.classList.remove('spinning');
    requestAnimationFrame(() => positionIndicator(document.querySelector('.seg-btn.active')));
  }
}

document.getElementById('autoForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const rawWorld = document.getElementById('autoWorld').value || 'live|';
  const sepIdx = rawWorld.indexOf('|');
  const source = sepIdx === -1 ? 'live' : rawWorld.slice(0, sepIdx);
  const world_name = sepIdx === -1 ? rawWorld : rawWorld.slice(sepIdx + 1);
  try {
    await api('/api/autobackup', {
      method: 'POST',
      body: JSON.stringify({
        enabled: document.getElementById('autoEnabled').checked,
        interval_minutes: Number(document.getElementById('autoInterval').value) || 30,
        max_backups: Number(document.getElementById('autoMaxBackups').value) || 0,
        source,
        world_name,
      }),
    });
    showToast('Auto-backup schedule saved.', 'ok');
    await loadAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
});

document.getElementById('pathsForm')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  try {
    await api('/api/settings/paths', {
      method: 'POST',
      body: JSON.stringify({
        saves_dir: document.getElementById('savesDirInput').value.trim(),
        cloud_sync_dir: document.getElementById('cloudSyncInput').value.trim(),
      }),
    });
    showToast('Paths saved.', 'ok');
    await loadAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
});

document.getElementById('backupNowBtn').addEventListener('click', () => {
  const target = cachedWorlds[0];
  if (!target) return showToast('No worlds detected yet.', 'error');
  backupWorld(target.source, target.name);
});

const topbarEl = document.querySelector('.topbar');
window.addEventListener('scroll', () => {
  if (topbarEl) topbarEl.classList.toggle('scrolled', window.scrollY > 8);
}, { passive: true });

refreshBtn.addEventListener('click', loadAll);
requestAnimationFrame(() => positionIndicator(document.querySelector('.seg-btn.active')));
loadAll();
