/* Minecraft Saves Backup Manager — Frontend Logic */

const toastEl = document.getElementById('toast');
const refreshBtn = document.getElementById('refreshBtn');
const modalBackdrop = document.getElementById('modalBackdrop');
const modalTitle = document.getElementById('modalTitle');
const modalDesc = document.getElementById('modalDesc');
const modalBody = document.getElementById('modalBody');
const modalConfirm = document.getElementById('modalConfirm');
const modalCancel = document.getElementById('modalCancel');

function showToast(msg, type = 'info') {
  if (window.Swal) {
    Swal.fire({
      toast: true,
      position: 'bottom-end',
      icon: type === 'error' ? 'error' : type === 'ok' ? 'success' : 'info',
      title: msg,
      showConfirmButton: false,
      timer: 3200,
      background: '#161a21',
      color: '#f2f4f7',
    });
    return;
  }
  toastEl.textContent = msg;
  toastEl.className = 'toast' + (type === 'error' ? ' is-error' : type === 'ok' ? ' is-ok' : '');
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => toastEl.classList.add('hidden'), 3500);
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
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

/* ---------- Sliding Segmented Tabs ---------- */
const tabBtns = Array.from(document.querySelectorAll('.seg-btn'));
const segIndicator = document.getElementById('segIndicator');

function positionIndicator(btn) {
  if (!btn || !segIndicator) return;
  segIndicator.style.width = `${btn.offsetWidth}px`;
  segIndicator.style.transform = `translateX(${btn.offsetLeft - 3}px)`;
}

function switchTab(name) {
  tabBtns.forEach((b) => {
    const active = b.dataset.tab === name;
    b.classList.toggle('active', active);
    b.setAttribute('aria-selected', String(active));
    if (active) positionIndicator(b);
  });
  document.querySelectorAll('.tab-panel').forEach((p) => {
    p.classList.toggle('active', p.id === `tab-${name}`);
  });
}

tabBtns.forEach((btn) => btn.addEventListener('click', () => switchTab(btn.dataset.tab)));
window.addEventListener('resize', () => positionIndicator(document.querySelector('.seg-btn.active')));

/* ---------- In-page Glass Modal ---------- */
let activeModalResolve = null;

function openModal({ title, desc, bodyHtml = '', confirmText = 'Confirm', danger = false }) {
  modalTitle.textContent = title;
  modalDesc.textContent = desc;
  modalBody.innerHTML = bodyHtml;
  modalConfirm.textContent = confirmText;
  modalConfirm.className = danger ? 'btn btn-danger' : 'btn btn-primary';
  if (danger) modalConfirm.style.borderColor = 'var(--danger-border)';
  modalBackdrop.classList.remove('hidden');
  const firstInput = modalBody.querySelector('input');
  if (firstInput) setTimeout(() => firstInput.focus(), 50);
  return new Promise((resolve) => { activeModalResolve = resolve; });
}

function closeModal(result) {
  modalBackdrop.classList.add('hidden');
  modalConfirm.style.borderColor = '';
  if (activeModalResolve) {
    activeModalResolve(result);
    activeModalResolve = null;
  }
}

modalCancel.addEventListener('click', () => closeModal(false));
modalConfirm.addEventListener('click', () => closeModal(true));
modalBackdrop.addEventListener('click', (e) => { if (e.target === modalBackdrop) closeModal(false); });
window.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !modalBackdrop.classList.contains('hidden')) closeModal(false); });

/* ---------- Renderers ---------- */
function renderRegionMap(coords) {
  if (!coords || !coords.length) return '';
  const xs = coords.map((c) => c[0]);
  const zs = coords.map((c) => c[1]);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minZ = Math.min(...zs);
  const maxZ = Math.max(...zs);
  const w = Math.max(1, maxX - minX + 1);
  const h = Math.max(1, maxZ - minZ + 1);
  const cell = 6;
  const rects = coords.map(([x, z]) =>
    `<rect x="${(x - minX) * cell}" y="${(z - minZ) * cell}" width="${cell - 1}" height="${cell - 1}" rx="1" fill="rgba(52,211,153,0.65)" />`
  ).join('');
  return `
    <div>
      <div class="chip-group-label">Explored Overworld Regions (${coords.length})</div>
      <svg width="100%" height="54" viewBox="0 0 ${w * cell} ${h * cell}" preserveAspectRatio="xMidYMid meet" style="background:rgba(255,255,255,0.02);border:1px solid var(--border);border-radius:6px;padding:4px">${rects}</svg>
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
    const fmt = (n) => (n > 0 ? `+${n}` : `${n}`);
    const mins = Math.round((d.play_time_ticks || 0) / 1200);
    out.innerHTML = `
      <div class="chips" style="margin-top:4px">
        <span class="chip">Playtime: ${fmt(mins)}m</span>
        <span class="chip">Days: ${fmt(d.minecraft_days ?? 0)}</span>
        <span class="chip">Deaths: ${fmt(d.deaths ?? 0)}</span>
        <span class="chip">Mob Kills: ${fmt(d.mob_kills ?? 0)}</span>
        <span class="chip">Blocks Mined: ${fmt(d.blocks_mined ?? 0)}</span>
        <span class="chip">Advancements: ${fmt(d.advancements ?? 0)}</span>
        <span class="chip">Regions (O/N/E): ${fmt(d.regions_overworld ?? 0)} / ${fmt(d.regions_nether ?? 0)} / ${fmt(d.regions_end ?? 0)}</span>
        <span class="chip">Size: ${fmt(d.size_mb ?? 0)} MB</span>
      </div>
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

function renderWorldCard(w, backups = []) {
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

  return `
    <article class="world-card">
      <div class="world-head">
        ${iconSrc ? `<img class="world-icon" src="${iconSrc}" alt="${escapeHtml(w.name)} icon" />` : `<div class="world-icon"></div>`}
        <div>
          <div class="world-title">
            <span>${escapeHtml(w.name)}</span>
            <span class="badge ${w.source === 'repo' ? 'badge-accent' : 'badge-info'}">${w.source === 'repo' ? 'Repo' : 'Live'}</span>
            <span class="badge ${isBackedUp ? 'badge-accent' : ''}" title="${isBackedUp ? 'Latest play state is backed up' : 'No compressed backup newer than last play'}">${isBackedUp ? 'Backed up' : 'Not backed up'}</span>
            ${w.locked ? `<span class="badge" style="border-color:var(--danger-border);color:var(--danger)">In use</span>` : ''}
          </div>
          <div class="world-sub tabular">
            ${escapeHtml(lvl.version || 'Unknown')} · ${escapeHtml(lvl.game_mode || '?')} · ${escapeHtml(lvl.difficulty || '?')} · ${w.size_mb} MB
          </div>
        </div>
      </div>

      <div class="stats-row tabular">
        <div class="stat-item"><span>Playtime</span><strong>${escapeHtml(stats.play_time || '—')}</strong></div>
        <div class="stat-item"><span>Days</span><strong>${lvl.minecraft_days ?? '—'}</strong></div>
        <div class="stat-item"><span>Advancements</span><strong>${adv.completed_count ?? 0}</strong></div>
        <div class="stat-item"><span>Deaths</span><strong>${stats.deaths ?? 0}</strong></div>
        <div class="stat-item"><span>Mob Kills</span><strong>${stats.mob_kills ?? 0}</strong></div>
        <div class="stat-item"><span>Regions (O / N / E)</span><strong>${reg.overworld ?? 0} / ${reg.nether ?? 0} / ${reg.end ?? 0}</strong></div>
      </div>

      ${inv.length ? `
        <div>
          <div class="chip-group-label">Inventory Preview</div>
          <div class="chips">${inv.map((i) => `<span class="chip">${escapeHtml(i.id)} ×${i.count}</span>`).join('')}</div>
        </div>
      ` : ''}

      ${topMined.length ? `
        <div>
          <div class="chip-group-label">Top Mined</div>
          <div class="chips">${topMined.map((m) => `<span class="chip">${escapeHtml(m.id)} (${m.count})</span>`).join('')}</div>
        </div>
      ` : ''}

      ${renderRegionMap(w.region_coords?.overworld)}

      <div class="world-foot">
        <span class="world-coords mono tabular">${lvl.player_pos ? `${lvl.player_pos.join(', ')} · Lvl ${lvl.player_xp_level ?? 0}` : 'No player position'}</span>
        <div class="row-actions">
          ${w.source === 'repo' ? `<button class="btn btn-secondary" onclick="restoreRepoWorld('${escapeHtml(w.name)}')">Restore</button>` : ''}
          <button class="btn btn-primary" onclick="backupWorld('${escapeHtml(w.source)}', '${escapeHtml(w.name)}')">Backup .zip</button>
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
    bodyHtml: `<label class="field">Optional note<input type="text" id="backupNoteInput" placeholder="e.g. Before Ender Dragon fight" /></label>`,
    confirmText: 'Create Backup',
  });
  if (!ok) return;
  const note = document.getElementById('backupNoteInput')?.value || '';
  try {
    showToast(`Compressing ${name}…`);
    await api('/api/backups/create', {
      method: 'POST',
      body: JSON.stringify({ source, world_name: name, note }),
    });
    showToast(`Backup created for ${name}.`, 'ok');
    await loadAll();
    switchTab('backups');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function restoreRepoWorld(worldName) {
  const ok = await openModal({
    title: `Restore ${worldName}`,
    desc: `Copy "${worldName}" directly from this repository into your Minecraft saves folder.`,
    bodyHtml: `
      <label class="field">Target folder name<input type="text" id="restoreRepoName" value="${escapeHtml(worldName)}" /></label>
      <label class="switch" style="margin-top:12px"><input type="checkbox" id="restoreRepoSafety" checked /><span class="switch-track"></span><span>Auto safety backup if folder exists</span></label>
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
    title: 'Restore Backup',
    desc: `Extract ${archiveFile} into your Minecraft saves folder.`,
    bodyHtml: `
      <label class="field">Target folder name<input type="text" id="restoreNameInput" value="${escapeHtml(worldName)}" /></label>
      <label class="switch" style="margin-top:12px"><input type="checkbox" id="restoreSafety" checked /><span class="switch-track"></span><span>Auto safety backup if folder exists</span></label>
    `,
    confirmText: 'Restore World',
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
    confirmText: 'Upload Release',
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
    title: 'Delete Backup Archive',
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
  } catch {}
  const ok = await openModal({
    title: `Load Git Commit ${commitHash}`,
    desc: `Stream "${message}" into your Minecraft saves folder without changing your Git branch.`,
    bodyHtml: `
      <label class="field">World folder in commit
        <select id="gitWorldSelect">
          ${detected.map((w) => `<option value="${escapeHtml(w)}">${escapeHtml(w)}</option>`).join('')}
        </select>
      </label>
      <label class="field" style="margin-top:12px">Restore as folder name
        <input type="text" id="gitTargetName" value="${escapeHtml(detected[0])} (${escapeHtml(commitHash)})" />
      </label>
    `,
    confirmText: 'Load into Minecraft',
  });
  if (!ok) return;
  const worldName = document.getElementById('gitWorldSelect')?.value || 'My New World';
  const targetName = document.getElementById('gitTargetName')?.value.trim() || `${worldName} (${commitHash})`;
  try {
    showToast(`Extracting ${commitHash}…`);
    const res = await api('/api/git/restore', {
      method: 'POST',
      body: JSON.stringify({ commit_hash: commitHash, world_name: worldName, target_name: targetName }),
    });
    showToast(`Loaded into ${res.restored_to}`, 'ok');
    await loadAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

/* ---------- Data Loader ---------- */
let cachedWorlds = [];

async function loadAll() {
  refreshBtn.classList.add('spinning');
  try {
    const [status, worlds, backups, git, ec] = await Promise.all([
      api('/api/status'),
      api('/api/worlds'),
      api('/api/backups'),
      api('/api/git/history'),
      api('/api/eaglercraft'),
    ]);

    document.getElementById('gitSize').textContent = `${status.git_size_mb} MB`;
    document.getElementById('backupsSize').textContent = `${status.backups_size_mb} MB`;
    document.getElementById('backupsCount').textContent = `${backups.backups.length} archive${backups.backups.length === 1 ? '' : 's'}`;
    document.getElementById('autoStatus').textContent = status.autobackup.enabled ? 'Active' : 'Off';
    document.getElementById('autoSub').textContent = status.autobackup.enabled
      ? `Every ${status.autobackup.interval_minutes}m · keep ${status.autobackup.max_backups || 'all'}`
      : 'Manual mode';
    document.getElementById('mcState').textContent = status.mc_saves_exists ? 'Connected' : 'Missing';
    document.getElementById('mcPath').textContent = status.mc_saves_dir;

    const allWorlds = [...worlds.live, ...worlds.repo];
    cachedWorlds = allWorlds;
    document.getElementById('worldsGrid').innerHTML = allWorlds.length
      ? allWorlds.map((w) => renderWorldCard(w, backups.backups)).join('')
      : '<div class="empty-state">No Minecraft worlds found.</div>';

    const autoSel = document.getElementById('autoWorld');
    autoSel.innerHTML = allWorlds.map((w) => {
      const val = `${w.source}|${w.name}`;
      const cur = `${status.autobackup.source}|${status.autobackup.world_name}`;
      return `<option value="${escapeHtml(val)}" ${val === cur ? 'selected' : ''}>[${w.source}] ${escapeHtml(w.name)}</option>`;
    }).join('');
    document.getElementById('autoEnabled').checked = !!status.autobackup.enabled;
    document.getElementById('autoInterval').value = status.autobackup.interval_minutes || 30;
    document.getElementById('autoMaxBackups').value = status.autobackup.max_backups ?? 10;
    const savesIn = document.getElementById('savesDirInput');
    const cloudIn = document.getElementById('cloudSyncInput');
    if (savesIn && !savesIn.value) savesIn.value = status.autobackup.saves_dir || '';
    if (cloudIn && !cloudIn.value) cloudIn.value = status.cloud_sync_dir || '';

    document.getElementById('backupsList').innerHTML = backups.backups.length
      ? backups.backups.map((b) => {
          const st = b.analysis?.stats || {};
          const lv = b.analysis?.level || {};
          return `
            <div class="list-row">
              <div>
                <div class="list-title">
                  <span>${escapeHtml(b.world_name)}</span>
                  <span class="badge tabular">${b.archive_size_mb} MB</span>
                  ${b.github_release ? `<span class="badge badge-accent">${escapeHtml(b.github_release)}</span>` : ''}
                </div>
                <div class="list-meta tabular">
                  ${escapeHtml(b.archive_file)} · ${escapeHtml(new Date(b.created_at).toLocaleString())}
                  ${b.note ? ` · “${escapeHtml(b.note)}”` : ''}
                  · Playtime ${escapeHtml(st.play_time || '—')} · Day ${lv.minecraft_days ?? '—'} · ${st.deaths ?? 0} deaths
                </div>
              </div>
              <div class="row-actions">
                <a class="btn btn-secondary" href="/api/backups/download/${encodeURIComponent(b.archive_file)}">Download</a>
                <button class="btn btn-secondary" onclick="verifyBackup('${escapeHtml(b.archive_file)}')">Verify</button>
                <button class="btn btn-primary" onclick="uploadRelease('${escapeHtml(b.archive_file)}')">Upload GH</button>
                <button class="btn btn-secondary" onclick="restoreBackup('${escapeHtml(b.archive_file)}', '${escapeHtml(b.world_name)}')">Restore</button>
                <button class="btn btn-danger" onclick="deleteBackup('${escapeHtml(b.archive_file)}')">Delete</button>
              </div>
            </div>
          `;
        }).join('')
      : '<div class="empty-state">No compressed backups yet. Click <strong>Backup .zip</strong> on any world in Overview.</div>';

    const diffA = document.getElementById('diffA');
    const diffB = document.getElementById('diffB');
    if (diffA && diffB) {
      const opts = backups.backups.map((b) => `<option value="${escapeHtml(b.id)}">${escapeHtml(b.world_name)} · ${escapeHtml(b.archive_size_mb)} MB (${escapeHtml(b.id)})</option>`).join('');
      diffA.innerHTML = opts;
      diffB.innerHTML = opts;
      if (backups.backups.length >= 2) diffA.selectedIndex = 1;
    }

    const ecEl = document.getElementById('eaglercraftList');
    if (ecEl) {
      const ecItems = ec.backups || [];
      ecEl.innerHTML = ecItems.length
        ? ecItems.map((item) => {
            const lv = item.analysis?.level || {};
            const reg = item.analysis?.regions || {};
            const inv = (lv.inventory_preview || []).slice(0, 8);
            const spawn = Array.isArray(lv.spawn) ? lv.spawn.join(', ') : '—';
            const diffTxt = item.size_diff_mb != null ? ` (diff +${item.size_diff_mb} MB)` : '';
            return `
              <div class="list-row" style="flex-direction:column;align-items:stretch;gap:8px">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
                  <div class="list-title">
                    <span>${escapeHtml(item.epk_file || item.file)} / ${escapeHtml(item.file || 'no .zip')}</span>
                    ${item.zip_size_mb != null ? `<span class="badge tabular">${item.zip_size_mb} MB .zip</span>` : ''}
                    ${item.epk_file ? `<span class="badge badge-info tabular">${item.epk_size_mb} MB .epk</span>` : ''}
                    ${item.epk_version ? `<span class="badge badge-accent">${escapeHtml(item.epk_version)}</span>` : ''}
                  </div>
                  <div class="row-actions">
                    ${item.file ? `<a class="btn btn-secondary" href="/api/eaglercraft/download/${encodeURIComponent(item.file)}">Download .zip</a>` : ''}
                    ${item.epk_file ? `<a class="btn btn-primary" href="/api/eaglercraft/download/${encodeURIComponent(item.epk_file)}">Download .epk</a>` : ''}
                  </div>
                </div>
                <div class="list-meta tabular">
                  <strong>Engine:</strong> ${escapeHtml(lv.version || 'Eaglercraft 1.8.x')} ·
                  <strong>Seed:</strong> <code class="mono">${escapeHtml(lv.seed || '—')}</code> ·
                  <strong>Mode:</strong> ${escapeHtml(lv.game_mode || 'Survival')} · ${escapeHtml(lv.difficulty || 'Normal')} · Spawn ${escapeHtml(spawn)}
                </div>
                <div class="list-meta tabular">
                  <strong>Day:</strong> ${lv.minecraft_days ?? '—'} ·
                  <strong>XP Lvl:</strong> ${lv.player_xp_level ?? 0} ·
                  <strong>Health:</strong> ${lv.player_health ?? '—'} ·
                  <strong>Pos:</strong> <code class="mono">${lv.player_pos ? lv.player_pos.join(', ') : '—'}</code> ·
                  <strong>Regions:</strong> ${reg.overworld ?? 0} Overworld ·
                  <strong>Size:</strong> ${item.epk_size_mb ?? '—'} MB vs ${item.zip_size_mb} MB${diffTxt}
                </div>
                ${inv.length ? `<div class="chips">${inv.map((i) => `<span class="chip">${escapeHtml(i.id)} ×${i.count}</span>`).join('')}</div>` : ''}
              </div>
            `;
          }).join('')
        : '<div class="empty-state">No Eaglercraft backups found in eaglercraft_backups/.</div>';
    }

    document.getElementById('gitHistory').innerHTML = git.commits.length
      ? git.commits.map((c) => `
          <div class="list-row">
            <div class="list-title">
              <code class="mono" style="font-size:0.78rem;color:var(--accent)">${escapeHtml(c.hash)}</code>
              <span>${escapeHtml(c.message)}</span>
            </div>
            <div class="row-actions">
              <span class="list-meta tabular" style="margin-right:8px">${escapeHtml(c.date)}</span>
              <button class="btn btn-secondary" onclick="restoreGitCommit('${escapeHtml(c.hash)}', '${escapeHtml(c.message)}')">Load Backup</button>
            </div>
          </div>
        `).join('')
      : '<div class="empty-state">No Git history found.</div>';
  } catch (err) {
    showToast(err.message, 'error');
  } finally {
    refreshBtn.classList.remove('spinning');
    positionIndicator(document.querySelector('.seg-btn.active'));
  }
}

document.getElementById('autoForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const [source, world_name] = (document.getElementById('autoWorld').value || 'live|').split('|');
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
positionIndicator(document.querySelector('.seg-btn.active'));
loadAll();
