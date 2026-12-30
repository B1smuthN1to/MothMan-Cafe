/* Unified Channels, Daily Loop, Viral Niche Radar, Harness Activity, and Delegation Hub. */
(() => {
  'use strict';
  let state = null;
  let nicheFilter = 'all';
  let promptOut = '';
  let promptMeta = '';
  let scheduleInfo = null;
  let loading = false;

  const call = (action, body = {}) => api('/api/studio/' + action, body);
  const activeNiche = () => (nicheFilter === 'all' ? 'horror' : nicheFilter);
  const matchNiche = item => nicheFilter === 'all' || (item.niche || 'horror') === nicheFilter;
  const err = e => toast(e.message || String(e), true);
  const safeHref = raw => {
    try {
      const u = new URL(raw);
      return u.protocol === 'https:' ? u.href : '';
    } catch { return ''; }
  };
  const copy = async (txt, msg = 'Copied prompt') => {
    try { await navigator.clipboard.writeText(txt); toast(msg); }
    catch { toast('Copy failed; select text in the preview box.', true); }
  };

  async function refresh(container) {
    if (loading) return;
    loading = true;
    try {
      state = await call('state');
      if (state.schedule && !scheduleInfo) scheduleInfo = state.schedule;
      paint(container);
    } catch (e) { err(e); }
    finally { loading = false; }
  }

  function paint(container) {
    if (!state) {
      container.innerHTML = '<div class="studio-wrap"><div class="studio-section">Loading channels &amp; agents...</div></div>';
      return;
    }
    const niches = state.niches || ['horror', 'comedy'];
    const channels = (state.channels || []).filter(matchNiche);
    const radarChannels = ((state.radar && state.radar.channels) || []).filter(matchNiche);
    const radarIdeas = ((state.radar && state.radar.ideas) || []).filter(matchNiche);
    const pipelineRuns = (state.pipeline_runs || []).filter(matchNiche);
    const verdictCls = v => v === 'VIRAL_CANDIDATE' ? 'st-done' : (v === 'REVISE' ? 'st-waiting' : (v === 'SWIPE_PAST' ? 'st-blocked' : ''));
    const metrics = state.metrics || { total_logged: 0, platforms: {} };
    const brief = state.latest_brief;
    const harnesses = state.harnesses || [];
    const routing = state.routing || {};
    const stageOrder = state.stage_order || [];
    const knownHarnesses = state.known_harnesses || ['Antigravity', 'Claude', 'OMP', 'Freehand'];
    const lastSync = (state.sync_history || [])[0];
    const sched = scheduleInfo || state.schedule || {};

    const streakLines = Object.entries(metrics.platforms || {})
      .filter(([, info]) => info.streak_signal)
      .map(([p, info]) => `<div class="studio-item"><span><strong>${esc(p.toUpperCase())}:</strong> ${esc(info.streak_signal)}</span></div>`).join('');

    const metricCards = Object.entries(metrics.platforms || {}).map(([p, info]) => `
      <div class="studio-card">
        <div class="studio-card-head"><strong>${esc(p.toUpperCase())}</strong><span class="st-pill">${esc(info.total_posts)} posts</span></div>
        <div class="studio-mono">Median: ${esc(Math.round(info.median_views || 0).toLocaleString())} views | 3x+ hits: ${esc(info.hit_count_window || 0)}</div>
        ${info.streak_signal ? '<span class="st-pill st-done">Streak active</span>' : '<span class="st-pill st-watch">Experiment mode</span>'}
      </div>`).join('') || `<div class="studio-card"><div class="muted">No posts logged yet. Add a channel below and click Pull Daily Stats.</div></div>`;

    container.innerHTML = `<div class="studio-wrap">
      <div class="studio-bar">
        <div class="studio-bar-group">
          <label class="studio-mono" for="st-niche">Niche</label>
          <select id="st-niche">
            <option value="all" ${nicheFilter === 'all' ? 'selected' : ''}>All niches</option>
            ${niches.map(n => `<option value="${esc(n)}" ${nicheFilter === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}
          </select>
          <span class="studio-mono">Posts: ${esc(metrics.total_logged || 0)}</span>
          ${lastSync ? `<span class="studio-mono">Last sync: ${esc(String(lastSync.timestamp || '').slice(0, 16).replace('T', ' '))}Z</span>` : '<span class="studio-mono">Never synced</span>'}
        </div>
        <div class="studio-bar-group">
          <button class="btn primary" id="st-pull">Pull Daily Stats</button>
          <button class="btn ok" id="st-prepare">Prepare Daily Brief</button>
          <button class="btn ghost" id="st-refresh">Refresh</button>
        </div>
      </div>

      <section class="studio-section">
        <h3><span>Channels &amp; Daily Loop</span><span class="studio-mono">Private in work/channels.json</span></h3>
        <div class="studio-grid">${metricCards}</div>
        ${streakLines}
        ${brief ? `<div class="studio-card">
          <div class="studio-card-head"><strong>Latest Brief (${esc(brief.date)})</strong><span class="st-pill st-running">${esc(brief.directive?.mode || '')}</span></div>
          <div class="muted">${esc(brief.directive?.summary || '')}</div>
          <div class="studio-mono">Stop boundary: review/&lt;slug&gt;/ only | Max auto-retakes: ${esc(brief.max_auto_retakes || 2)}</div>
        </div>` : ''}
        <form class="studio-form" id="st-ch-form">
          <label>Platform<select name="platform"><option value="youtube">YouTube</option><option value="tiktok">TikTok</option><option value="instagram">Instagram</option></select></label>
          <label>Handle or URL<input name="url" placeholder="@yourchannel or https://..." required></label>
          <label>Niche<input name="niche" list="st-niches-dl" value="${esc(activeNiche())}" placeholder="horror, comedy..."></label>
          <label>Format lane<input name="series_format" value="analog-kaiju" placeholder="analog-kaiju, town-rule"></label>
          <button class="btn primary" type="submit">Add Channel</button>
        </form>
        <datalist id="st-niches-dl">${niches.map(n => `<option value="${esc(n)}">`).join('')}</datalist>
        <div class="studio-list">
          ${channels.map(c => `<div class="studio-item">
            <div class="studio-item-meta">
              <strong>[${esc(c.platform)}] ${esc(c.handle)}</strong>
              <span class="studio-mono">niche=${esc(c.niche || 'horror')} | format=${esc(c.series_format || 'default')} | ${esc(c.url)}</span>
            </div>
            <button class="btn ghost-bad" data-rm-ch="${esc(c.platform)}" data-rm-url="${esc(c.url)}">Remove</button>
          </div>`).join('') || '<div class="muted">No channels configured for this niche yet.</div>'}
        </div>
        <details>
          <summary class="studio-mono">Daily schedule (${esc(sched.time || '08:00')})</summary>
          <div class="studio-form" style="margin-top:8px">
            <label>Time (24h HH:MM)<input id="st-sched-time" value="${esc(sched.time || '08:00')}"></label>
            <label>Optional agent CLI<input id="st-sched-cmd" placeholder="optional headless command"></label>
            <button class="btn ghost" id="st-sched-preview" type="button">Preview Schedule</button>
            <button class="btn ok" id="st-sched-apply" type="button">Register Windows Task</button>
          </div>
          ${sched.slash_schedule_prompt ? `<div class="studio-mono" style="margin-top:8px"><strong>/schedule prompt:</strong> ${esc(sched.slash_schedule_prompt)}</div>` : ''}
          ${sched.schtasks_command ? `<div class="studio-mono" style="margin-top:4px"><strong>schtasks:</strong> ${esc(sched.schtasks_command)}</div>` : ''}
        </details>
      </section>

      <section class="studio-section">
        <h3>
          <span>Viral Niche Radar (${esc(nicheFilter === 'all' ? 'All niches' : nicheFilter)})</span>
          <button class="btn ghost" id="st-radar-prompt" type="button">Copy Research Prompt</button>
        </h3>
        <div class="studio-grid">
          <div class="studio-card">
            <strong>Track viral channel</strong>
            <form class="studio-form" id="st-rc-form">
              <label>Platform<select name="platform"><option value="tiktok">TikTok</option><option value="youtube">YouTube</option><option value="instagram">Instagram</option></select></label>
              <label>Handle<input name="handle" placeholder="@reference" required></label>
              <label>Niche<input name="niche" list="st-niches-dl" value="${esc(activeNiche())}"></label>
              <label>URL (optional)<input name="url" placeholder="https://..."></label>
              <label style="grid-column:1/-1">Why it goes viral<input name="why_viral" placeholder="Hook speed, lighting, pacing, twist..."></label>
              <button class="btn primary" type="submit">Add Radar Channel</button>
            </form>
            <div class="studio-list">
              ${radarChannels.map(rc => {
                const href = safeHref(rc.url);
                return `<div class="studio-item">
                  <div class="studio-item-meta">
                    <strong>[${esc(rc.platform)}] ${href ? `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(rc.handle)}</a>` : esc(rc.handle)}</strong>
                    <span class="studio-mono">niche=${esc(rc.niche)} ${rc.why_viral ? '| ' + esc(rc.why_viral) : ''}</span>
                  </div>
                  <button class="btn ghost-bad" data-rm-rc="${esc(rc.id)}">Remove</button>
                </div>`;
              }).join('') || '<div class="muted">No reference channels tracked in this niche yet.</div>'}
            </div>
          </div>

          <div class="studio-card">
            <strong>Track viral idea / hook</strong>
            <form class="studio-form" id="st-ri-form">
              <label>Platform<select name="platform"><option value="tiktok">TikTok</option><option value="youtube">YouTube</option><option value="instagram">Instagram</option></select></label>
              <label>Niche<input name="niche" list="st-niches-dl" value="${esc(activeNiche())}"></label>
              <label style="grid-column:1/-1">Idea title<input name="title" placeholder="Concise concept or twist" required></label>
              <label>Hook pattern<input name="hook_pattern" placeholder="First 3s visual + line"></label>
              <label>Views note<input name="views_note" placeholder="e.g. 2.1M in 4d"></label>
              <button class="btn primary" type="submit">Add Idea</button>
            </form>
            <div class="studio-list">
              ${radarIdeas.map(idea => `<div class="studio-item">
                <div class="studio-item-meta">
                  <strong>${esc(idea.title)} <span class="st-pill st-${esc(idea.status)}">${esc(idea.status)}</span></strong>
                  <span class="studio-mono">[${esc(idea.platform)}] ${esc(idea.niche)} ${idea.views_note ? '| ' + esc(idea.views_note) : ''} ${idea.hook_pattern ? '| ' + esc(idea.hook_pattern) : ''}</span>
                </div>
                <div class="studio-bar-group">
                  <select data-idea-status="${esc(idea.id)}" aria-label="Idea status">
                    ${['watch', 'queued', 'tested'].map(s => `<option value="${s}" ${idea.status === s ? 'selected' : ''}>${s}</option>`).join('')}
                  </select>
                  <button class="btn ghost" data-idea-prompt="${esc(idea.id)}" data-idea-niche="${esc(idea.niche)}">Prompt</button>
                  <button class="btn ghost-bad" data-rm-ri="${esc(idea.id)}">Remove</button>
                </div>
              </div>`).join('') || '<div class="muted">No viral ideas tracked in this niche yet.</div>'}
            </div>
          </div>
        </div>
      </section>

      <section class="studio-section">
        <h3><span>3-Variant Test Pipeline &amp; TikTok Brain Rotter Judge</span><span class="studio-mono">Kill weak storyboards before full render</span></h3>
        <form class="studio-form" id="st-pipe-form">
          <label>Run slug<input name="slug" placeholder="pier-signal-test" required></label>
          <label>Niche<input name="niche" list="st-niches-dl" value="${esc(activeNiche())}"></label>
          <label style="grid-column:span 2">Concept<input name="concept" placeholder="Core premise to spin into A/B/C variants"></label>
          <button class="btn primary" type="submit">Start 3-Variant Run</button>
        </form>
        <div class="studio-list">
          ${pipelineRuns.map(run => `<div class="studio-card">
            <div class="studio-card-head">
              <div>
                <strong>${esc(run.slug)}</strong>
                <span class="st-pill ${run.status === 'promoted' ? 'st-done' : (run.ready_to_promote ? 'st-running' : 'st-watch')}">${esc(run.status)}</span>
                <span class="studio-mono">niche=${esc(run.niche)}${run.leader_id ? ` | leader=${esc(run.leader_id)} (${esc(run.leader_score)}/100)` : ''}</span>
              </div>
              <div class="studio-bar-group">
                <button class="btn ghost" type="button" data-pipe-prompt="variants" data-pipe-slug="${esc(run.slug)}">Copy 3-Variant Prompt</button>
                <button class="btn primary" type="button" data-pipe-prompt="judge" data-pipe-slug="${esc(run.slug)}">Copy Brain Rotter Prompt</button>
                <button class="btn ok" type="button" data-pipe-promote="${esc(run.slug)}" ${run.leader_id && run.status !== 'promoted' ? '' : 'disabled'}>Promote Winner</button>
              </div>
            </div>
            ${run.concept ? `<div class="muted" style="font-size:.82rem">${esc(run.concept)}</div>` : ''}
            <div class="studio-grid">
              ${(run.variants || []).map(v => {
                const rev = v.review;
                return `<div class="studio-item" style="flex-direction:column;align-items:stretch">
                  <div class="studio-card-head">
                    <strong>Variant ${esc(v.id)}</strong>
                    ${rev ? `<span class="st-pill ${verdictCls(rev.verdict)}">${esc(rev.total_score)}/100 ${esc(rev.verdict)}</span>` : '<span class="st-pill">unscored</span>'}
                  </div>
                  <div class="studio-mono">${esc(v.lens || '')}</div>
                  ${v.hook ? `<div style="font-size:.82rem">"${esc(v.hook)}"</div>` : '<div class="muted" style="font-size:.8rem">Hook pending</div>'}
                  <div class="studio-mono">${v.frame1_path ? 'frame1=' + esc(v.frame1_path) : 'no frame1'} | ${v.storyboard_path ? 'board=' + esc(v.storyboard_path) : 'no storyboard'}</div>
                  ${rev?.note ? `<div class="muted" style="font-size:.8rem">Judge: ${esc(rev.note)}</div>` : ''}
                </div>`;
              }).join('')}
            </div>
          </div>`).join('') || '<div class="muted">No 3-variant test runs yet for this niche. Start one above before rendering full videos.</div>'}
        </div>
        <details>
          <summary class="studio-mono">Manual quick-score a variant</summary>
          <form class="studio-form" id="st-score-form" style="margin-top:8px">
            <label>Slug<input name="slug" placeholder="run slug" required></label>
            <label>Variant<select name="variant"><option>A</option><option>B</option><option>C</option></select></label>
            <label>Scroll stop<input name="scroll_stop" type="number" min="0" max="20" value="15"></label>
            <label>Hook punch<input name="hook_punch" type="number" min="0" max="20" value="15"></label>
            <label>Pacing<input name="pacing_resets" type="number" min="0" max="20" value="15"></label>
            <label>Phone clarity<input name="phone_clarity" type="number" min="0" max="20" value="15"></label>
            <label>Payoff<input name="payoff_rewatch" type="number" min="0" max="20" value="15"></label>
            <label style="grid-column:span 2">Verdict note<input name="verdict_note" placeholder="Why you stayed or swiped"></label>
            <button class="btn ok" type="submit">Save Score</button>
          </form>
        </details>
      </section>

      <section class="studio-section">
        <h3><span>Live Harness Activity</span><span class="studio-mono">OMP, Antigravity, Claude, Freehand</span></h3>
        <div class="studio-grid">
          ${harnesses.map(h => `<div class="studio-card">
            <div class="studio-card-head">
              <strong>${esc(h.harness)}</strong>
              <span class="st-pill st-${esc(h.status)}">${esc(h.status)}</span>
            </div>
            <div class="studio-mono">Stage: ${esc(h.stage)}${h.tier ? ' | tier=' + esc(h.tier) : ''}</div>
            <div class="studio-mono">Episode: ${esc(h.episode || '-')}</div>
            ${h.note ? `<div class="muted" style="font-size:.82rem">${esc(h.note)}</div>` : ''}
            <div class="studio-card-head">
              <span class="studio-mono">${h.updated_at ? esc(h.updated_at.slice(0, 19).replace('T', ' ')) + 'Z' : 'No heartbeat yet'}</span>
              <button class="btn ghost" data-clear-h="${esc(h.harness)}" style="padding:2px 8px;font-size:.75rem">Reset</button>
            </div>
          </div>`).join('')}
        </div>
        <form class="studio-form" id="st-hb-form">
          <label>Harness<input name="harness" list="st-harness-dl" value="Claude" required></label>
          <label>Stage<input name="stage" value="model_rig"></label>
          <label>Status<select name="status"><option value="running">running</option><option value="waiting">waiting</option><option value="blocked">blocked</option><option value="done">done</option><option value="idle">idle</option></select></label>
          <label>Episode<input name="episode" placeholder="optional id"></label>
          <label>Tier<select name="tier"><option value="lightweight">lightweight</option><option value="balanced">balanced</option><option value="heavy">heavy</option></select></label>
          <label>Note<input name="note" placeholder="short status note"></label>
          <button class="btn ghost" type="submit">Update Status</button>
        </form>
        <datalist id="st-harness-dl">${knownHarnesses.map(h => `<option value="${esc(h)}">`).join('')}</datalist>
      </section>

      <section class="studio-section">
        <h3>
          <span>Sub-Agent Delegation &amp; Token-Efficient Prompts</span>
          <span class="studio-bar-group">
            <input id="st-prompt-ep" placeholder="episode ID (optional)" style="background:var(--panel2);color:var(--text);border:1px solid var(--line2);border-radius:var(--r-sm);padding:4px 8px;font-size:.8rem">
            <button class="btn ok" id="st-save-routing" type="button">Save Routing</button>
          </span>
        </h3>
        <div style="overflow:auto">
          <table class="studio-table">
            <thead><tr><th>Stage</th><th>Harness</th><th>Model Tier</th><th>Scope</th><th>Action</th></tr></thead>
            <tbody>
              ${stageOrder.map(st => {
                const r = routing[st] || {};
                return `<tr data-route-row="${esc(st)}">
                  <td><strong>${esc(r.label || st)}</strong></td>
                  <td><select data-route="harness">${knownHarnesses.map(h => `<option value="${esc(h)}" ${r.harness === h ? 'selected' : ''}>${esc(h)}</option>`).join('')}</select></td>
                  <td><select data-route="tier">${['lightweight', 'balanced', 'heavy'].map(t => `<option value="${t}" ${r.tier === t ? 'selected' : ''}>${t}</option>`).join('')}</select></td>
                  <td class="muted">${esc(r.goal || '')}</td>
                  <td><button class="btn primary" type="button" data-gen-stage="${esc(st)}">Copy Prompt</button></td>
                </tr>`;
              }).join('')}
            </tbody>
          </table>
        </div>
        ${promptOut ? `<div>
          <div class="studio-card-head" style="margin-bottom:6px">
            <span class="studio-mono">${esc(promptMeta)}</span>
            <button class="btn ghost" id="st-copy-out" type="button">Copy Again</button>
          </div>
          <textarea class="studio-prompt" id="st-prompt-box" readonly>${esc(promptOut)}</textarea>
        </div>` : '<div class="muted">Pick a stage to generate a single-scope, token-efficient prompt with automatic heartbeat commands.</div>'}
      </section>
    </div>`;

    bind(container);
  }

  function bind(container) {
    container.querySelector('#st-niche').onchange = e => { nicheFilter = e.target.value; paint(container); };
    container.querySelector('#st-refresh').onclick = () => refresh(container);
    container.querySelector('#st-pull').onclick = async () => {
      try {
        const res = await call('channel_pull', {});
        state = res.state;
        const p = res.pull || {};
        toast(p.needs_setup ? p.warnings[0] : `Synced ${p.updated || 0} post(s)${p.warnings?.length ? ` (${p.warnings.length} warning)` : ''}`);
        paint(container);
      } catch (e) { err(e); }
    };
    container.querySelector('#st-prepare').onclick = async () => {
      try {
        const res = await call('loop_prepare', { skip_pull: false });
        state = res.state;
        toast(`Prepared brief for ${res.brief?.date || 'today'}`);
        paint(container);
      } catch (e) { err(e); }
    };
    container.querySelector('#st-ch-form').onsubmit = async e => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try { state = await call('channel_add', Object.fromEntries(fd)); toast('Channel saved privately'); paint(container); }
      catch (ex) { err(ex); }
    };
    container.querySelectorAll('[data-rm-ch]').forEach(btn => btn.onclick = async () => {
      try { state = await call('channel_remove', { platform: btn.dataset.rmCh, url: btn.dataset.rmUrl }); toast('Channel removed'); paint(container); }
      catch (ex) { err(ex); }
    });
    const prevBtn = container.querySelector('#st-sched-preview');
    const applyBtn = container.querySelector('#st-sched-apply');
    const runSched = async apply => {
      const time = container.querySelector('#st-sched-time').value.trim() || '08:00';
      const agent_cmd = container.querySelector('#st-sched-cmd').value.trim();
      try {
        scheduleInfo = await call('loop_schedule', { time, agent_cmd, apply });
        toast(apply ? 'Windows daily task registered' : 'Schedule preview updated');
        paint(container);
      } catch (ex) { err(ex); }
    };
    if (prevBtn) prevBtn.onclick = () => runSched(false);
    if (applyBtn) applyBtn.onclick = () => runSched(true);

    container.querySelector('#st-rc-form').onsubmit = async e => {
      e.preventDefault();
      try { state = await call('radar_add_channel', Object.fromEntries(new FormData(e.target))); toast('Radar channel saved'); paint(container); }
      catch (ex) { err(ex); }
    };
    container.querySelectorAll('[data-rm-rc]').forEach(btn => btn.onclick = async () => {
      try { state = await call('radar_remove_channel', { id: btn.dataset.rmRc }); paint(container); }
      catch (ex) { err(ex); }
    });
    container.querySelector('#st-ri-form').onsubmit = async e => {
      e.preventDefault();
      try { state = await call('radar_add_idea', Object.fromEntries(new FormData(e.target))); toast('Viral idea added'); paint(container); }
      catch (ex) { err(ex); }
    };
    container.querySelectorAll('[data-idea-status]').forEach(sel => sel.onchange = async () => {
      try { state = await call('radar_update_idea', { id: sel.dataset.ideaStatus, status: sel.value }); paint(container); }
      catch (ex) { err(ex); }
    });
    container.querySelectorAll('[data-rm-ri]').forEach(btn => btn.onclick = async () => {
      try { state = await call('radar_remove_idea', { id: btn.dataset.rmRi }); paint(container); }
      catch (ex) { err(ex); }
    });
    container.querySelector('#st-pipe-form').onsubmit = async e => {
      e.preventDefault();
      try { state = await call('pipeline_create', Object.fromEntries(new FormData(e.target))); toast('3-variant run created'); paint(container); }
      catch (ex) { err(ex); }
    };
    container.querySelector('#st-score-form').onsubmit = async e => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target));
      for (const k of ['scroll_stop', 'hook_punch', 'pacing_resets', 'phone_clarity', 'payoff_rewatch']) body[k] = Number(body[k]);
      try { state = await call('pipeline_score', body); toast('Brain Rotter score saved'); paint(container); }
      catch (ex) { err(ex); }
    };
    container.querySelectorAll('[data-pipe-prompt]').forEach(btn => btn.onclick = async () => {
      try {
        const res = await call('pipeline_prompt', { slug: btn.dataset.pipeSlug, kind: btn.dataset.pipePrompt });
        promptOut = res.text;
        promptMeta = `${res.stage} -> ${res.harness} (${res.tier})`;
        await copy(promptOut, `Copied ${btn.dataset.pipePrompt} prompt`);
        paint(container);
      } catch (ex) { err(ex); }
    });
    container.querySelectorAll('[data-pipe-promote]').forEach(btn => btn.onclick = async () => {
      try {
        const res = await call('pipeline_promote', { slug: btn.dataset.pipePromote });
        state = res.state;
        toast(`Promoted Variant ${res.winner?.variant?.id || ''} to full production`);
        paint(container);
      } catch (ex) { err(ex); }
    });
    const gen = async (stage, extra = {}) => {
      const episode_id = container.querySelector('#st-prompt-ep')?.value.trim() || '';
      try {
        const res = await call('stage_prompt', { stage, niche: extra.niche || activeNiche(), episode_id, idea_id: extra.idea_id || '' });
        promptOut = res.text;
        promptMeta = `${res.stage} -> ${res.harness} (${res.tier})`;
        await copy(promptOut, `Copied ${res.stage} prompt for ${res.harness}`);
        paint(container);
      } catch (ex) { err(ex); }
    };
    container.querySelector('#st-radar-prompt').onclick = () => gen('radar_research');
    container.querySelectorAll('[data-idea-prompt]').forEach(btn => btn.onclick = () => gen('script', { idea_id: btn.dataset.ideaPrompt, niche: btn.dataset.ideaNiche }));
    container.querySelectorAll('[data-gen-stage]').forEach(btn => btn.onclick = () => gen(btn.dataset.genStage));
    const copyOut = container.querySelector('#st-copy-out');
    if (copyOut) copyOut.onclick = () => copy(promptOut);

    container.querySelector('#st-hb-form').onsubmit = async e => {
      e.preventDefault();
      try { state = await call('harness_update', Object.fromEntries(new FormData(e.target))); toast('Harness status updated'); paint(container); }
      catch (ex) { err(ex); }
    };
    container.querySelectorAll('[data-clear-h]').forEach(btn => btn.onclick = async () => {
      try { state = await call('harness_clear', { harness: btn.dataset.clearH }); paint(container); }
      catch (ex) { err(ex); }
    });
    container.querySelector('#st-save-routing').onclick = async () => {
      const routing = {};
      container.querySelectorAll('[data-route-row]').forEach(row => {
        const st = row.dataset.routeRow;
        routing[st] = {
          harness: row.querySelector('[data-route=harness]').value,
          tier: row.querySelector('[data-route=tier]').value,
        };
      });
      try {
        state = await call('routing_save', { routing });
        toast('Sub-agent routing saved');
        paint(container);
      } catch (ex) { err(ex); }
    };
  }

  window.StudioHub = {
    render(container) {
      if (state) paint(container);
      refresh(container);
    },
  };
})();
