/* Social media account connections (Settings) and approved-only upload panel (Ready to Publish). */
(() => {
  'use strict';
  const post = (action, body = {}) => api('/api/social/' + action, body);
  const PLATFORMS = [
    ['youtube', 'YouTube Shorts'],
    ['instagram', 'Instagram Reels'],
    ['tiktok', 'TikTok'],
  ];
  const STATES = {
    untested: 'Untested',
    connected: 'OAuth connected (untested)',
    verified: 'Verified (read-only probe passed)',
    failed: 'Probe failed',
    disconnected: 'Disconnected',
  };
  const ACCOUNT_ID_HINTS = {
    youtube: {label: 'Channel ID (optional)', placeholder: 'Auto-detected on read-only test'},
    instagram: {label: 'Instagram User ID (required)', placeholder: 'Numeric IG Business/Creator User ID'},
    tiktok: {label: 'TikTok Open ID (optional)', placeholder: 'Auto-detected via OAuth or test'},
  };
  const changed = () => document.dispatchEvent(new Event('socialaccountschanged'));
  let oauthMessageHandler = null;
  window.addEventListener('message', ev => {
    if (ev.origin !== window.location.origin || ev.data?.type !== 'social-oauth-done') return;
    if (oauthMessageHandler) oauthMessageHandler(ev.data);
  });

  function mountAccounts(root) {
    if (!root) return;
    if (root.dataset.mounted === '1') {
      root._reloadAccounts?.();
      return;
    }
    root.dataset.mounted = '1';
    root.innerHTML = `<div class="social-accounts flow">
      <div class="conn-picker">
        <label>Social account<select data-s="picker" disabled></select></label>
        <button type="button" class="btn" data-s="new">New account</button>
      </div>
      <div role="status" aria-atomic="true" class="row">
        <strong class="conn-state" data-s="state">Loading accounts...</strong>
        <span class="muted" data-s="notice"></span>
      </div>
      <div class="flow" data-s="fields" hidden>
        <div class="form-grid">
          <label>Account name<input type="text" maxlength="64" autocomplete="off" data-s="name" placeholder="e.g. Mothman Cafe YT"></label>
          <label>Platform<select data-s="platform">
            <option value="youtube">YouTube</option>
            <option value="instagram">Instagram</option>
            <option value="tiktok">TikTok</option>
          </select></label>
          <label>Handle<input type="text" maxlength="128" autocomplete="off" data-s="handle" placeholder="@channel"></label>
          <label><span data-s="accountIdLabel">Channel / IG User / Open ID</span><input type="text" maxlength="128" autocomplete="off" data-s="account_id"></label>
        </div>
        <div class="form-grid">
          <label>OAuth Client ID / Client Key<input type="text" maxlength="256" autocomplete="off" spellcheck="false" data-s="client_id"></label>
          <label>Scopes (space or comma separated)<input type="text" maxlength="1024" autocomplete="off" spellcheck="false" data-s="scopes" placeholder="Leave blank for platform defaults"></label>
        </div>
        <div class="form-grid">
          <label>Access token (session-only unless remembered)<input type="password" autocomplete="new-password" spellcheck="false" data-s="access_token" placeholder="Paste token or connect via OAuth"></label>
          <label>Refresh token (optional)<input type="password" autocomplete="new-password" spellcheck="false" data-s="refresh_token"></label>
          <label>OAuth Client Secret (optional)<input type="password" autocomplete="new-password" spellcheck="false" data-s="client_secret"></label>
        </div>
        <label class="conn-check"><input type="checkbox" data-s="remember"> Remember credentials in Windows Credential Manager</label>
        <div class="muted" data-s="secretHint">Secrets stay in memory for this session unless remembered. Never stored in social-accounts.json.</div>
      </div>
      <div class="issue error" role="alert" data-s="issue" hidden></div>
      <div class="actions">
        <button type="button" class="btn primary" data-s="save" disabled>Save account</button>
        <button type="button" class="btn ghost" data-s="discard" hidden>Discard edits</button>
        <button type="button" class="btn" data-s="oauth" hidden>Connect via OAuth</button>
        <button type="button" class="btn ok" data-s="test" hidden>Test account (read-only)</button>
        <button type="button" class="btn ghost" data-s="refresh">Reload</button>
      </div>
      <div class="actions">
        <button type="button" class="btn" data-s="disconnect" hidden>Disconnect</button>
        <button type="button" class="btn" data-s="forget" hidden>Forget credentials</button>
        <button type="button" class="btn ghost-bad" data-s="delete" hidden>Delete account</button>
      </div>
    </div>`;

    const f = Object.fromEntries([...root.querySelectorAll('[data-s]')].map(n => [n.dataset.s, n]));
    let accounts = [], current = null, canRemember = false, busy = false, dirty = false;

    const showIssue = (msg = '') => { f.issue.textContent = msg; f.issue.hidden = !msg; };

    function updatePlatformHints() {
      const hint = ACCOUNT_ID_HINTS[f.platform.value] || ACCOUNT_ID_HINTS.youtube;
      f.accountIdLabel.textContent = hint.label;
      f.account_id.placeholder = hint.placeholder;
    }

    function updateButtons() {
      const saved = Boolean(current && current.id && !dirty);
      const existing = Boolean(current && current.id);
      f.fields.inert = busy;
      f.picker.disabled = busy;
      f.new.disabled = busy;
      f.refresh.disabled = busy;
      f.save.disabled = busy || !f.name.value.trim() || (!dirty && existing);
      f.save.hidden = saved;
      f.discard.hidden = !dirty || !current;
      f.discard.disabled = busy;
      f.oauth.hidden = !saved;
      f.oauth.disabled = busy || !current?.client_id;
      f.oauth.title = current?.client_id ? '' : 'Add an OAuth Client ID and save first';
      f.test.hidden = !saved;
      f.test.disabled = busy || !current?.has_token;
      f.test.title = current?.has_token ? '' : 'Add an access token or connect via OAuth first';
      f.disconnect.hidden = !saved || current?.state === 'disconnected';
      f.disconnect.disabled = busy;
      f.forget.hidden = !saved || !(current?.has_token || current?.remembered);
      f.forget.disabled = busy;
      f.delete.hidden = !saved;
      f.delete.disabled = busy;
      f.remember.disabled = !canRemember || Boolean(current?.remembered);
      f.remember.parentNode.hidden = !canRemember && !current?.remembered;
      f.secretHint.textContent = current?.remembered
        ? 'Credentials remembered in Windows Credential Manager. Use Forget credentials to clear.'
        : 'Secrets stay in memory for this session unless remembered. Never stored in social-accounts.json.' +
          (canRemember ? '' : ' Credential Manager unavailable on this system.');
      if (current) {
        const st = dirty ? 'untested' : (current.id ? (current.state || 'untested') : 'untested');
        f.state.dataset.state = st;
        f.state.textContent = dirty ? 'Unsaved changes' : (current.id ? (STATES[st] || st) : 'New account (unsaved)');
      } else {
        f.state.dataset.state = 'untested';
      }
    }

    function fillPicker(selectedId) {
      f.picker.innerHTML = [
        ...accounts.map(a => `<option value="${esc(a.id)}">${esc(a.name)} (${esc(a.platform)}${a.handle ? ' ' + esc(a.handle) : ''})</option>`),
        '<option value="">New account</option>',
      ].join('');
      f.picker.value = selectedId || '';
    }

    function fillForm(acc) {
      current = acc;
      dirty = false;
      f.fields.hidden = !acc;
      f.access_token.value = '';
      f.refresh_token.value = '';
      f.client_secret.value = '';
      fillPicker(acc?.id || '');
      if (!acc) {
        f.state.textContent = accounts.length ? 'Select an account' : 'No social accounts configured';
        f.notice.textContent = '';
        showIssue('');
        updateButtons();
        return;
      }
      f.name.value = acc.name || '';
      f.platform.value = acc.platform || 'youtube';
      f.handle.value = acc.handle || '';
      f.account_id.value = acc.account_id || acc.extra?.ig_user_id || acc.extra?.tiktok_open_id || '';
      f.client_id.value = acc.client_id || '';
      f.scopes.value = (acc.scopes || []).join(' ');
      f.remember.checked = Boolean(acc.remembered);
      updatePlatformHints();
      const flags = [];
      if (acc.has_token) flags.push(acc.env_backed ? 'Env token active' : (acc.remembered ? 'Remembered in Vault' : 'Session token active'));
      if (acc.token_expires_at) flags.push('Expires ' + acc.token_expires_at);
      f.notice.textContent = flags.join(' | ');
      if (acc.error) showIssue(acc.error); else showIssue('');
      updateButtons();
    }

    async function loadAccounts(selectId) {
      busy = true;
      updateButtons();
      try {
        const res = await post('accounts-list');
        accounts = res.accounts || [];
        canRemember = Boolean(res.can_remember);
        const targetId = selectId !== undefined ? selectId : (current?.id || accounts[0]?.id || '');
        const found = accounts.find(a => a.id === targetId) || null;
        fillForm(found);
      } catch (e) {
        showIssue(e.message);
      } finally {
        busy = false;
        updateButtons();
      }
    }

    function switchAccount(targetId) {
      if (dirty && !confirm('Discard unsaved social account changes?')) {
        f.picker.value = current?.id || '';
        return;
      }
      if (!targetId) {
        fillForm({ id: '', platform: 'youtube', name: '', handle: '', account_id: '', client_id: '', scopes: [], remembered: false, has_token: false });
        f.name.focus();
        return;
      }
      fillForm(accounts.find(a => a.id === targetId) || null);
    }

    f.picker.onchange = () => switchAccount(f.picker.value);
    f.new.onclick = () => switchAccount('');
    f.discard.onclick = () => {
      if (current?.id) fillForm(accounts.find(a => a.id === current.id) || null);
      else fillForm(accounts[0] || null);
    };

    f.fields.addEventListener('input', e => {
      if (!current) return;
      dirty = true;
      if (e.target === f.platform) updatePlatformHints();
      f.notice.textContent = 'Save locally before connecting or testing.';
      showIssue('');
      updateButtons();
    });
    f.fields.addEventListener('change', e => {
      if (!current) return;
      if (e.target === f.platform || e.target === f.remember) {
        dirty = true;
        if (e.target === f.platform) updatePlatformHints();
        f.notice.textContent = 'Save locally before connecting or testing.';
        updateButtons();
      }
    });

    f.save.onclick = async () => {
      busy = true;
      showIssue('');
      updateButtons();
      try {
        const payload = {
          id: current?.id || undefined,
          version: current?.version || undefined,
          name: f.name.value,
          platform: f.platform.value,
          handle: f.handle.value,
          account_id: f.account_id.value,
          client_id: f.client_id.value,
          scopes: f.scopes.value,
          remember: f.remember.checked,
          extra: current?.extra || {},
        };
        if (f.access_token.value) payload.access_token = f.access_token.value;
        if (f.refresh_token.value) payload.refresh_token = f.refresh_token.value;
        if (f.client_secret.value) payload.client_secret = f.client_secret.value;
        const res = await post('accounts-save', payload);
        toast('Saved social account');
        await loadAccounts(res.account.id);
        changed();
      } catch (e) {
        showIssue(e.message);
      } finally {
        busy = false;
        updateButtons();
      }
    };

    f.oauth.onclick = async () => {
      if (!current?.id) return;
      busy = true;
      showIssue('');
      updateButtons();
      try {
        const res = await post('oauth-start', { id: current.id });
        const pop = window.open(res.auth_url, 'studio-social-oauth', 'width=640,height=760');
        if (!pop) toast('Allow popups to complete OAuth sign-in.', true);
        f.notice.textContent = 'Waiting for OAuth callback...';
      } catch (e) {
        showIssue(e.message);
      } finally {
        busy = false;
        updateButtons();
      }
    };

    f.test.onclick = async () => {
      if (!current?.id) return;
      busy = true;
      showIssue('');
      f.state.textContent = 'Testing (read-only)...';
      updateButtons();
      try {
        const res = await post('accounts-test', { id: current.id });
        toast(`Verified ${res.account.name}`);
        await loadAccounts(res.account.id);
        changed();
      } catch (e) {
        showIssue(e.message);
        await loadAccounts(current.id);
      } finally {
        busy = false;
        updateButtons();
      }
    };

    f.disconnect.onclick = async () => {
      if (!current?.id) return;
      try {
        await post('accounts-disconnect', { id: current.id, version: current.version });
        toast('Disconnected account session');
        await loadAccounts(current.id);
        changed();
      } catch (e) { showIssue(e.message); }
    };

    f.forget.onclick = async () => {
      if (!current?.id || !confirm('Forget stored credentials for this social account?')) return;
      try {
        await post('accounts-forget', { id: current.id, version: current.version });
        toast('Cleared account credentials');
        await loadAccounts(current.id);
        changed();
      } catch (e) { showIssue(e.message); }
    };

    f.delete.onclick = async () => {
      if (!current?.id || !confirm('Delete this social account configuration?')) return;
      try {
        await post('accounts-delete', { id: current.id, version: current.version });
        toast('Deleted social account');
        current = null;
        dirty = false;
        await loadAccounts(undefined);
        changed();
      } catch (e) { showIssue(e.message); }
    };

    f.refresh.onclick = () => {
      if (dirty && !confirm('Discard unsaved social account changes?')) return;
      loadAccounts(current?.id || undefined);
    };

    oauthMessageHandler = data => {
      if (!root.isConnected) return;
      if (data.ok) toast(`Connected ${data.platform} via OAuth`);
      else toast(data.error || 'OAuth connection failed', true);
      loadAccounts(current?.id || undefined);
      changed();
    };

    root._reloadAccounts = () => { if (!dirty) loadAccounts(current?.id || undefined); };
    loadAccounts(undefined);
  }

  function mountUpload(root, ep) {
    if (!root || !ep || ep.unregistered) return;
    let platform = 'youtube';
    let pkg = null, cuts = [], thumbs = [], accounts = [], publications = {};
    let previewData = null, activeJobId = '', pollTimer = null, busyAction = false;
    const selectedAccountByPlatform = {};

    const cleanup = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };

    function platformAccounts() {
      return accounts.filter(a => a.platform === platform);
    }

    function invalidatePreview() {
      if (!previewData) return;
      previewData = null;
      const box = root.querySelector('[data-u="previewBox"]');
      const gate = root.querySelector('[data-u="confirmGate"]');
      const chk = root.querySelector('[data-u="confirmCheck"]');
      const btn = root.querySelector('[data-u="uploadBtn"]');
      if (box) box.innerHTML = '';
      if (gate) gate.hidden = true;
      if (chk) chk.checked = false;
      if (btn) btn.disabled = true;
    }

    function updateCharCounters() {
      for (const elCount of root.querySelectorAll('[data-count-for]')) {
        const key = elCount.dataset.countFor;
        const inp = root.querySelector(`[data-f="${key}"]`);
        if (!inp) continue;
        const len = inp.value.length;
        const rec = Number(elCount.dataset.rec || 0);
        const max = Number(elCount.dataset.max || 0);
        elCount.textContent = rec ? `${len} / ${rec} rec (${max} max)` : `${len} / ${max}`;
        elCount.dataset.over = len > max ? 'error' : (rec && len > rec ? 'warn' : '');
      }
    }

    function readFormIntoPkg() {
      if (!pkg) return;
      const sec = pkg[platform];
      const val = k => root.querySelector(`[data-f="${k}"]`)?.value ?? '';
      const chk = k => Boolean(root.querySelector(`[data-f="${k}"]`)?.checked);
      const list = k => val(k).split(',').map(s => s.trim()).filter(Boolean);
      const tags = k => val(k).split(/[\s,]+/).map(s => s.trim()).filter(Boolean);
      if (platform === 'youtube') {
        Object.assign(sec, {
          cut: val('cut'),
          is_short: chk('is_short'),
          title: val('title'),
          description: val('description'),
          tags: list('tags'),
          hashtags: tags('hashtags'),
          visibility: val('visibility'),
          category_id: val('category_id'),
          made_for_kids: chk('made_for_kids'),
          thumbnail: val('thumbnail'),
          schedule_at: val('schedule_at'),
          pinned_comment: val('pinned_comment'),
        });
      } else if (platform === 'instagram') {
        Object.assign(sec, {
          cut: val('cut'),
          caption: val('caption'),
          hashtags: tags('hashtags'),
          share_to_feed: chk('share_to_feed'),
          cover_timestamp_ms: Math.max(0, parseInt(val('cover_timestamp_ms') || '0', 10) || 0),
          thumbnail: val('thumbnail'),
          audio_name: val('audio_name'),
          schedule_at: '',
          pinned_comment: val('pinned_comment'),
        });
      } else {
        Object.assign(sec, {
          cut: val('cut'),
          mode: val('mode'),
          title: val('title'),
          hashtags: tags('hashtags'),
          privacy_level: val('privacy_level'),
          disable_duet: chk('disable_duet'),
          disable_stitch: chk('disable_stitch'),
          disable_comment: chk('disable_comment'),
          cover_timestamp_ms: Math.max(0, parseInt(val('cover_timestamp_ms') || '0', 10) || 0),
          is_aigc: chk('is_aigc'),
          sound_search_hint: val('sound_search_hint'),
          schedule_at: '',
          pinned_comment: val('pinned_comment'),
        });
      }
    }

    function renderReceipt(rec) {
      if (!rec) return '';
      const link = rec.url && rec.url.startsWith('https://')
        ? `<a class="btn ghost" href="${esc(rec.url)}" target="_blank" rel="noopener noreferrer">Open link</a>`
        : '';
      return `<div class="subpanel row" style="margin-bottom:10px">
        <div>
          ${pill('approved', rec.status || 'uploaded')}
          <strong style="margin-left:6px">${esc(rec.account_name || rec.platform)}</strong>
          <span class="mono-meta" style="margin-left:6px">${esc(rec.cut || '')} | ${esc(rec.uploaded_at || '')}</span>
          ${rec.video_id ? `<div class="mono-meta">ID: ${esc(rec.video_id)}</div>` : ''}
        </div>
        ${link}
      </div>`;
    }

    function renderFields() {
      const sec = pkg[platform] || {};
      const cutOpts = cuts.map(c => `<option value="${esc(c)}" ${sec.cut === c ? 'selected' : ''}>${esc(c)}</option>`).join('');
      const thumbOpts = '<option value="">None</option>' + thumbs.map(t => `<option value="${esc(t)}" ${sec.thumbnail === t ? 'selected' : ''}>${esc(t)}</option>`).join('');

      if (platform === 'youtube') {
        return `<div class="form-grid">
          <div class="field"><label>Approved cut</label><select data-f="cut">${cutOpts}</select></div>
          <div class="field"><label>Visibility</label><select data-f="visibility">
            ${['private', 'unlisted', 'public'].map(v => `<option value="${v}" ${sec.visibility === v ? 'selected' : ''}>${v}</option>`).join('')}
          </select></div>
          <div class="field"><label>Category ID</label><input type="text" data-f="category_id" value="${esc(sec.category_id || '24')}"></div>
          <div class="field"><label>Thumbnail</label><select data-f="thumbnail">${thumbOpts}</select></div>
        </div>
        <div class="check-list" style="margin-bottom:8px">
          <label class="check-label"><input type="checkbox" data-f="is_short" ${sec.is_short ? 'checked' : ''}>YouTube Short</label>
          <label class="check-label"><input type="checkbox" data-f="made_for_kids" ${sec.made_for_kids ? 'checked' : ''}>Made for kids</label>
        </div>
        <div class="field"><label>Title <span class="social-char-count" data-count-for="title" data-rec="60" data-max="100"></span></label><input type="text" maxlength="120" data-f="title" value="${esc(sec.title || '')}"></div>
        <div class="field"><label>Description <span class="social-char-count" data-count-for="description" data-max="5000"></span></label><textarea rows="3" data-f="description">${esc(sec.description || '')}</textarea></div>
        <div class="form-grid">
          <div class="field"><label>Tags (comma separated, total <= 500)</label><input type="text" data-f="tags" value="${esc((sec.tags || []).join(', '))}"></div>
          <div class="field"><label>Hashtags</label><input type="text" data-f="hashtags" value="${esc((sec.hashtags || []).join(' '))}"></div>
        </div>
        <div class="form-grid">
          <div class="field"><label>Schedule At (ISO UTC, requires private)</label><input type="text" data-f="schedule_at" value="${esc(sec.schedule_at || '')}" placeholder="2026-12-31T18:00:00Z"></div>
          <div class="field"><label>Top-level comment (manual pin)</label><input type="text" data-f="pinned_comment" value="${esc(sec.pinned_comment || '')}"></div>
        </div>`;
      }
      if (platform === 'instagram') {
        return `<div class="form-grid">
          <div class="field"><label>Approved cut</label><select data-f="cut">${cutOpts}</select></div>
          <div class="field"><label>Cover timestamp (ms)</label><input type="number" min="0" data-f="cover_timestamp_ms" value="${esc(sec.cover_timestamp_ms ?? 0)}"></div>
          <div class="field"><label>Thumbnail reference</label><select data-f="thumbnail">${thumbOpts}</select></div>
          <div class="field"><label>Audio name (optional)</label><input type="text" data-f="audio_name" value="${esc(sec.audio_name || '')}"></div>
        </div>
        <div class="check-list" style="margin-bottom:8px">
          <label class="check-label"><input type="checkbox" data-f="share_to_feed" ${sec.share_to_feed !== false ? 'checked' : ''}>Share Reel to feed</label>
        </div>
        <div class="field"><label>Caption <span class="social-char-count" data-count-for="caption" data-max="2200"></span></label><textarea rows="3" data-f="caption">${esc(sec.caption || '')}</textarea></div>
        <div class="form-grid">
          <div class="field"><label>Hashtags</label><input type="text" data-f="hashtags" value="${esc((sec.hashtags || []).join(' '))}"></div>
          <div class="field"><label>Pinned comment note (manual)</label><input type="text" data-f="pinned_comment" value="${esc(sec.pinned_comment || '')}"></div>
        </div>`;
      }
      return `<div class="form-grid">
        <div class="field"><label>Approved cut</label><select data-f="cut">${cutOpts}</select></div>
        <div class="field"><label>Posting mode</label><select data-f="mode">
          <option value="inbox_draft" ${sec.mode !== 'direct_post' ? 'selected' : ''}>inbox_draft (recommended for in-app sound)</option>
          <option value="direct_post" ${sec.mode === 'direct_post' ? 'selected' : ''}>direct_post</option>
        </select></div>
        <div class="field"><label>Privacy level</label><select data-f="privacy_level">
          ${['SELF_ONLY', 'MUTUAL_FOLLOW_FRIENDS', 'FOLLOWER_OF_CREATOR', 'PUBLIC_TO_EVERYONE'].map(v => `<option value="${v}" ${(sec.privacy_level || 'SELF_ONLY') === v ? 'selected' : ''}>${v}</option>`).join('')}
        </select></div>
        <div class="field"><label>Cover timestamp (ms)</label><input type="number" min="0" data-f="cover_timestamp_ms" value="${esc(sec.cover_timestamp_ms ?? 0)}"></div>
      </div>
      <div class="field"><label>Title / Caption <span class="social-char-count" data-count-for="title" data-rec="150" data-max="2200"></span></label><textarea rows="2" data-f="title">${esc(sec.title || '')}</textarea></div>
      <div class="form-grid">
        <div class="field"><label>Hashtags</label><input type="text" data-f="hashtags" value="${esc((sec.hashtags || []).join(' '))}"></div>
        <div class="field"><label>Sound search hint</label><input type="text" data-f="sound_search_hint" value="${esc(sec.sound_search_hint || '')}"></div>
      </div>
      <div class="check-list" style="margin-bottom:8px">
        <label class="check-label"><input type="checkbox" data-f="disable_duet" ${sec.disable_duet ? 'checked' : ''}>Disable duet</label>
        <label class="check-label"><input type="checkbox" data-f="disable_stitch" ${sec.disable_stitch ? 'checked' : ''}>Disable stitch</label>
        <label class="check-label"><input type="checkbox" data-f="disable_comment" ${sec.disable_comment ? 'checked' : ''}>Disable comments</label>
        <label class="check-label"><input type="checkbox" data-f="is_aigc" ${sec.is_aigc ? 'checked' : ''}>Label AI-generated</label>
      </div>
      <div class="field"><label>Pinned comment note (manual)</label><input type="text" data-f="pinned_comment" value="${esc(sec.pinned_comment || '')}"></div>`;
    }

    function renderPanel() {
      const acctList = platformAccounts();
      const savedAcct = selectedAccountByPlatform[platform];
      const chosenAcct = acctList.some(a => a.id === savedAcct) ? savedAcct : (acctList[0]?.id || '');
      selectedAccountByPlatform[platform] = chosenAcct;
      const acctOpts = acctList.length
        ? acctList.map(a => `<option value="${esc(a.id)}" ${a.id === chosenAcct ? 'selected' : ''}>${esc(a.name)}${a.handle ? ' (' + esc(a.handle) + ')' : ''}</option>`).join('')
        : '<option value="">No account configured for this platform</option>';
      root.innerHTML = `<div class="row" style="margin-bottom:10px">
          <h4 class="section-h">Platform Upload (Approved Cuts Only)</h4>
          <button type="button" class="btn ghost" data-u="manageAccounts">Social Accounts</button>
        </div>
        <div class="chips" style="margin-bottom:12px">
          ${PLATFORMS.map(([k, lbl]) => `<button type="button" class="chip ${platform === k ? 'on' : ''}" data-u-tab="${k}">${lbl}${publications[k] ? ' (Uploaded)' : ''}</button>`).join('')}
        </div>
        ${renderReceipt(publications[platform])}
        <div class="field"><label>Target account</label><select data-u="account">${acctOpts}</select></div>
        <div data-u="fields">${renderFields()}</div>
        <div class="actions" style="margin-top:8px">
          <button type="button" class="btn" data-u="savePkg">Save Package</button>
          <button type="button" class="btn primary" data-u="previewBtn" ${acctList.length ? '' : 'disabled'}>Preview / Dry Run</button>
        </div>
        <div data-u="previewBox" style="margin-top:10px"></div>
        <div data-u="confirmGate" class="subpanel flow" style="margin-top:10px" hidden>
          <label class="check-label">
            <input type="checkbox" data-u="confirmCheck">
            <span>I reviewed the approved cut, target account, and metadata, and confirm uploading now.</span>
          </label>
          <div class="actions">
            <button type="button" class="btn ok" data-u="uploadBtn" disabled>Upload Now</button>
            <button type="button" class="btn warn" data-u="cancelBtn" hidden>Cancel Upload</button>
          </div>
          <div class="muted" data-u="progressStatus"></div>
        </div>`;

      updateCharCounters();
      root.querySelector('[data-u="manageAccounts"]').onclick = () => Studio.showSettings();
      root.querySelectorAll('[data-u-tab]').forEach(btn => {
        btn.onclick = () => {
          if (activeJobId) return toast('Wait for the active upload to finish or cancel it first.', true);
          readFormIntoPkg();
          platform = btn.dataset.uTab;
          previewData = null;
          renderPanel();
        };
      });
      const acctSel = root.querySelector('[data-u="account"]');
      acctSel.onchange = () => {
        selectedAccountByPlatform[platform] = acctSel.value;
        invalidatePreview();
      };
      const fieldsEl = root.querySelector('[data-u="fields"]');
      fieldsEl.oninput = () => { readFormIntoPkg(); updateCharCounters(); invalidatePreview(); };
      fieldsEl.onchange = e => {
        if (e.target.tagName === 'SELECT' || e.target.type === 'checkbox') {
          readFormIntoPkg();
          invalidatePreview();
        }
      };

      const saveBtn = root.querySelector('[data-u="savePkg"]');
      const previewBtn = root.querySelector('[data-u="previewBtn"]');

      saveBtn.onclick = async () => {
        if (busyAction || activeJobId) return;
        readFormIntoPkg();
        busyAction = true;
        saveBtn.disabled = true;
        try {
          await post('package-save', { episode: ep.id, package: pkg });
          toast('Saved upload-package.json');
        } catch (e) { toast(e.message, true); }
        finally { busyAction = false; saveBtn.disabled = false; }
      };

      previewBtn.onclick = async () => {
        if (busyAction || activeJobId) return;
        readFormIntoPkg();
        const accountId = acctSel.value;
        if (!accountId) return toast('Select a configured account first.', true);
        busyAction = true;
        previewBtn.disabled = true;
        previewBtn.textContent = 'Validating...';
        try {
          const res = await post('preview', { episode: ep.id, platform, account_id: accountId, package: pkg });
          previewData = res;
          const errs = (res.errors || []).map(x => `<div class="issue error">${esc(x)}</div>`).join('');
          const warns = (res.warnings || []).map(x => `<div class="issue warning">${esc(x)}</div>`).join('');
          root.querySelector('[data-u="previewBox"]').innerHTML = `
            <div class="subpanel flow">
              <div class="row">
                ${pill(res.ok ? 'approved' : 'retake', res.ok ? 'Dry-run PASS' : 'Validation errors')}
                <span class="mono-meta">${esc(res.cut)} (${fmtBytes(res.cut_size)}) | SHA ${esc((res.cut_sha256 || '').slice(0, 12))}</span>
              </div>
              ${errs}${warns}
              <details><summary class="muted">Inspect validated payload</summary>
                <pre class="upload-pre">${esc(JSON.stringify(res.payload_summary, null, 2))}</pre>
              </details>
            </div>`;
          const gate = root.querySelector('[data-u="confirmGate"]');
          const chk = root.querySelector('[data-u="confirmCheck"]');
          const upBtn = root.querySelector('[data-u="uploadBtn"]');
          chk.checked = false;
          upBtn.disabled = true;
          gate.hidden = !(res.ok && res.ticket);
        } catch (e) {
          toast(e.message, true);
        } finally {
          busyAction = false;
          previewBtn.disabled = !platformAccounts().length;
          previewBtn.textContent = 'Preview / Dry Run';
        }
      };

      const chk = root.querySelector('[data-u="confirmCheck"]');
      const upBtn = root.querySelector('[data-u="uploadBtn"]');
      const cancelBtn = root.querySelector('[data-u="cancelBtn"]');
      const statusEl = root.querySelector('[data-u="progressStatus"]');

      chk.onchange = () => { upBtn.disabled = !(chk.checked && previewData?.ticket && !activeJobId); };

      cancelBtn.onclick = async () => {
        if (!activeJobId) return;
        try { await post('cancel', { job_id: activeJobId }); statusEl.textContent = 'Cancelling upload...'; }
        catch (e) { toast(e.message, true); }
      };

      upBtn.onclick = async () => {
        if (!chk.checked || !previewData?.ticket || activeJobId) return;
        const accountId = acctSel.value;
        upBtn.disabled = true;
        cancelBtn.hidden = false;
        statusEl.textContent = 'Starting upload...';
        try {
          const res = await post('upload', {
            episode: ep.id,
            platform,
            account_id: accountId,
            package: pkg,
            ticket: previewData.ticket,
            confirmed: true,
          });
          activeJobId = res.job.job_id;
          cleanup();
          pollTimer = setInterval(async () => {
            if (!root.isConnected) { cleanup(); return; }
            try {
              const p = await post('progress', { job_id: activeJobId });
              const job = p.job;
              statusEl.textContent = `${job.stage} (${job.percent}%)`;
              if (job.status === 'done') {
                cleanup();
                activeJobId = '';
                cancelBtn.hidden = true;
                publications[platform] = job.receipt;
                previewData = null;
                toast(`Uploaded to ${platform}`);
                await load(true);
              } else if (job.status === 'failed' || job.status === 'cancelled') {
                cleanup();
                activeJobId = '';
                cancelBtn.hidden = true;
                previewData = null;
                statusEl.textContent = job.error || 'Upload stopped.';
                toast(job.error || 'Upload stopped.', true);
              }
            } catch (err) {
              cleanup();
              activeJobId = '';
              cancelBtn.hidden = true;
              toast(err.message, true);
            }
          }, 500);
        } catch (e) {
          cancelBtn.hidden = true;
          statusEl.textContent = e.message;
          toast(e.message, true);
        }
      };
    }

    async function hydrate() {
      root.innerHTML = '<div class="muted">Loading upload package...</div>';
      try {
        const [pkgRes, acctRes] = await Promise.all([
          post('package-get', { episode: ep.id }),
          post('accounts-list'),
        ]);
        if (!root.isConnected) return;
        pkg = pkgRes.package;
        cuts = pkgRes.cuts || [];
        thumbs = pkgRes.thumbnails || [];
        publications = pkgRes.publications || {};
        accounts = acctRes.accounts || [];
        renderPanel();
      } catch (e) {
        root.innerHTML = `<div class="issue error">${esc(e.message)}</div>`;
      }
    }

    const onAcctChange = async () => {
      if (!root.isConnected) {
        document.removeEventListener('socialaccountschanged', onAcctChange);
        return;
      }
      if (activeJobId) return;
      try {
        readFormIntoPkg();
        const res = await post('accounts-list');
        accounts = res.accounts || [];
        if (pkg) renderPanel();
      } catch (_) {}
    };
    document.addEventListener('socialaccountschanged', onAcctChange);
    hydrate();
  }

  window.Social = { mountAccounts, mountUpload };
})();
