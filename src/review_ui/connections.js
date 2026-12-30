(() => {
  'use strict';
  const post = (action, body = {}) => api('/api/providers/' + action, body);
  const profiles = async () => (await post('list')).profiles;
  const fallbackFormats = {auto: 'Auto', responses: 'Responses', chat: 'Chat Completions',
    messages: 'Anthropic Messages', interactions: 'Interactions', generateContent: 'generateContent',
    speech: 'Audio Speech', realtime: 'Realtime', elevenlabs: 'ElevenLabs TTS', cartesia: 'Cartesia Sonic',
    deepgram: 'Deepgram Aura', fishaudio: 'Fish Audio TTS', google_tts: 'Google Cloud TTS',
    azure_ssml: 'Azure Speech SSML'};
  const states = {untested: 'Untested', checking: 'Checking', reachable: 'Service reachable, model not verified',
    verified: 'Model verified', failed: 'Failed', disconnected: 'Disconnected'};
  const changed = () => document.dispatchEvent(new Event('profileschanged'));
  const capabilities = ['image', 'audio', 'video', 'temperature', 'instructions', 'speed'];
  const option = (text, value) => new Option(text, value);
  const AUTO_POLL_KEY = 'mothman.modelAutoPoll';

  function readAutoPoll() {
    try { return localStorage.getItem(AUTO_POLL_KEY) !== '0'; } catch (_) { return true; }
  }
  function saveAutoPoll(val) {
    try { localStorage.setItem(AUTO_POLL_KEY, val ? '1' : '0'); } catch (_) {}
  }

  function mount(root) {
    if (root.querySelector('.connections')) return;
    root.innerHTML = `<div class="connections flow">
      <div class="conn-picker">
        <label>Connection profile<select data-c="picker" disabled></select></label>
        <button type="button" class="btn" data-c="new" disabled>New profile</button>
      </div>
      <div role="status" aria-atomic="true" class="row">
        <strong class="conn-state" data-c="state">Loading profiles...</strong>
        <span class="muted" data-c="notice"></span>
      </div>
      <div class="flow" data-c="fields" hidden>
        <div class="form-grid">
          <label>Profile name<input type="text" maxlength="64" autocomplete="off" data-c="name" placeholder="Name this connection"></label>
          <label>Purpose<select data-c="purpose"><option value="agent">Agent</option><option value="speech">Speech</option></select></label>
          <label>Provider<select data-c="provider"></select></label>
          <div class="model-field" data-c="modelWrap">
            <div class="model-label-row">
              <label for="conn-model-input">Model ID</label>
              <span class="muted" data-c="modelHint" style="font-weight:400;font-size:11.5px"></span>
            </div>
            <div class="model-input-row">
              <input id="conn-model-input" type="text" data-c="model" maxlength="160" autocomplete="off" spellcheck="false"
                role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="conn-model-list"
                placeholder="Click to pick or type a model ID">
              <button type="button" class="btn model-toggle" data-c="modelToggle" aria-label="Toggle model list" title="Show available models">v</button>
            </div>
            <div class="model-menu" data-c="modelMenu" hidden>
              <div class="model-menu-head">
                <input type="search" class="model-search" data-c="modelSearch" autocomplete="off" spellcheck="false"
                  aria-label="Search models" placeholder="Search models...">
                <button type="button" class="btn model-poll-btn" data-c="pollModels">Poll endpoint</button>
              </div>
              <div class="model-menu-meta">
                <span data-c="modelStatus">Preset models</span>
                <label class="model-autopoll"><input type="checkbox" data-c="autoPoll">Auto-poll when ready</label>
              </div>
              <ul class="model-list" id="conn-model-list" role="listbox" data-c="modelList"></ul>
            </div>
          </div>
        </div>
        <div class="flow" data-c="endpoint" hidden>
          <label>Base URL or full API route<input type="text" data-c="base" autocomplete="off" spellcheck="false" inputmode="url" maxlength="512" placeholder="https://host.example/proxy/v1"></label>
          <div class="muted">Never include a key in a URL. HTTP is only allowed on loopback.</div>
          <div class="check-list" data-c="localChecks">
            <label class="conn-check"><input type="checkbox" data-c="local">Allow a trusted local server</label>
            <label class="conn-check"><input type="checkbox" data-c="anonymous">Server needs no API key</label>
          </div>
        </div>
        <div class="form-grid" data-c="extras" hidden>
          <label data-c="serviceField">Compatible service<select data-c="compatibility"><option value="auto">Chat Completions or full route</option><option value="openai">OpenAI Chat and Responses</option><option value="anthropic">Anthropic Messages</option><option value="google">Google Gemini</option></select></label>
          <label data-c="voiceField">Voice ID for connection test<input type="text" data-c="probe_voice" list="conn-voices" maxlength="128" autocomplete="off"><datalist id="conn-voices" data-c="voiceList"></datalist></label>
        </div>
        <div class="flow" data-c="custom" hidden>
          <strong class="section-h">Supported by this model</strong>
          <div class="check-list" data-c="capabilities">
            ${capabilities.map(k => `<label class="conn-check"><input type="checkbox" data-c="${k}">${k[0].toUpperCase() + k.slice(1)}</label>`).join('')}
          </div>
        </div>
        <label data-c="formatField" hidden>Format<select data-c="override"></select></label>
        <div class="conn-route" aria-live="polite" aria-atomic="true">
          <strong data-c="format"></strong><code data-c="destination"></code><div class="muted" data-c="support"></div>
        </div>
        <div data-c="credentials">
          <label>API key<input type="password" data-c="key" autocomplete="new-password" spellcheck="false" maxlength="2048" aria-describedby="conn-key-hint"></label>
          <label class="conn-check"><input type="checkbox" data-c="remember">Remember key in Windows Credential Manager</label>
          <div class="muted" id="conn-key-hint" data-c="keyHint"></div>
        </div>
      </div>
      <div class="issue error" role="alert" data-c="issue" hidden></div>
      <div class="actions">
        <button type="button" class="btn primary" data-c="save" disabled>Save profile</button>
        <button type="button" class="btn ghost" data-c="discard" hidden>Discard edits</button>
        <button type="button" class="btn ghost" data-c="refresh">Reload profiles</button>
      </div>
      <div class="conn-test" data-c="test" hidden>
        <strong class="section-h">Test connection</strong>
        <samp data-c="sample"></samp>
        <label class="conn-check"><input type="checkbox" data-c="consent">I agree to send this test. The provider may charge for it.</label>
        <div class="actions">
          <button type="button" class="btn primary" data-c="connect">Connect</button>
          <button type="button" class="btn" data-c="reach">Check service without key</button>
        </div>
        <div class="muted" data-c="retention"></div>
      </div>
      <div class="actions">
        <button type="button" class="btn warn" data-c="cancel" hidden>Stop check</button>
        <button type="button" class="btn" data-c="disconnect" hidden>Disconnect</button>
        <button type="button" class="btn" data-c="forget" hidden>Forget key</button>
        <button type="button" class="btn ghost-bad" data-c="delete" hidden>Delete profile</button>
      </div>
    </div>`;
    const field = Object.fromEntries([...root.querySelectorAll('[data-c]')].map(node => [node.dataset.c, node]));
    const {purpose, provider, model, picker, consent, key, remember, override} = field;
    let catalog, current, resolved, busy = false, dirty = false, checking = false;
    let resolution = 0, timer, probe = 0;
    let modelMenuOpen = false, modelPolling = false, modelPollSeq = 0, activeModelIdx = -1;
    let polledModels = [], polledCacheKey = '', modelPollError = '', modelPollNote = '';
    field.autoPoll.checked = readAutoPoll();

    const selected = () => ({id: current.id, version: current.version});
    const custom = () => provider.value === 'custom';
    const speech = () => purpose.value === 'speech';
    const providers = () => catalog?.catalog?.[purpose.value] || [];
    const preset = () => providers().find(p => p.id === provider.value);
    const editableBase = () => custom() || !!preset()?.editable_base;
    const localPreset = () => !!preset()?.default_local;
    const customVoice = () => speech() && (custom() || !!preset()?.custom_voice);
    const supportsPoll = () => preset()?.supports_model_poll !== false;
    const formatLabel = k => catalog?.catalog?.formats?.[k] || fallbackFormats[k] || k;
    const issue = (text = '') => {
      field.issue.textContent = text;
      field.issue.hidden = !text;
    };

    function canReuseSavedKey() {
      if (!current || !current.has_key) return false;
      if (current.purpose !== purpose.value || current.provider !== provider.value) return false;
      if (editableBase()) {
        const curBase = (current.base || '').trim().replace(/\/+$/, '');
        const formBase = field.base.value.trim().replace(/\/+$/, '');
        if (curBase !== formBase || Boolean(current.local) !== field.local.checked) return false;
      }
      return true;
    }

    function pollReady() {
      if (!supportsPoll()) return false;
      if (editableBase() && !field.base.value.trim()) return false;
      const isAnon = (custom() || localPreset()) && field.anonymous.checked;
      return isAnon || Boolean(key.value.trim()) || canReuseSavedKey();
    }

    function currentPollKey() {
      const isAnon = (custom() || localPreset()) && field.anonymous.checked;
      const rawK = key.value.trim();
      let kh = 2166136261;
      for (let i = 0; i < rawK.length; i++) kh = Math.imul(kh ^ rawK.charCodeAt(i), 16777619) >>> 0;
      const authSig = isAnon ? 'anon' : (rawK ? 'typed:' + rawK.length + ':' + kh.toString(16) : (canReuseSavedKey() ? 'saved:' + current.id + ':' + current.version : 'none'));
      return [purpose.value, provider.value, editableBase() ? field.base.value.trim() : '',
        custom() ? field.compatibility.value : '', field.local.checked ? '1' : '0', authSig].join('|');
    }

    function presetModelItems() {
      const models = preset()?.models || catalog?.models?.[purpose.value]?.[provider.value] || [];
      return models.map(m => ({id: m, label: '', owner: '', source: 'preset'}));
    }

    function combinedModels() {
      const merged = [];
      const seen = new Set();
      if (polledCacheKey === currentPollKey()) {
        for (const item of polledModels) {
          if (!item?.id || seen.has(item.id)) continue;
          seen.add(item.id);
          merged.push(item);
        }
      }
      for (const item of presetModelItems()) {
        if (seen.has(item.id)) continue;
        seen.add(item.id);
        merged.push(item);
      }
      return merged;
    }

    function filterModels(query) {
      const all = combinedModels();
      const tokens = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
      if (!tokens.length) return all;
      return all.filter(item => {
        const hay = `${item.id} ${item.label || ''} ${item.owner || ''} ${item.source || ''}`.toLowerCase();
        return tokens.every(tok => hay.includes(tok));
      });
    }

    function updateModelControls() {
      const live = polledCacheKey === currentPollKey() && polledModels.length > 0;
      const ready = pollReady();
      field.pollModels.disabled = busy || modelPolling || !supportsPoll() || !ready;
      field.pollModels.textContent = modelPolling ? 'Polling...' : (live ? 'Refresh models' : 'Poll endpoint');
      field.autoPoll.parentNode.hidden = !supportsPoll();
      if (!supportsPoll()) {
        field.modelHint.textContent = 'Presets';
      } else if (modelPolling) {
        field.modelHint.textContent = 'Polling...';
      } else if (live) {
        field.modelHint.textContent = `${polledModels.length} live`;
      } else if (ready) {
        field.modelHint.textContent = 'Click to browse / poll';
      } else {
        field.modelHint.textContent = 'Set key to poll';
      }
    }

    function renderModelMenu() {
      updateModelControls();
      const q = field.modelSearch.value;
      const all = combinedModels();
      const list = filterModels(q);
      if (activeModelIdx >= list.length) activeModelIdx = list.length - 1;

      if (modelPolling) {
        field.modelStatus.textContent = 'Polling endpoint for available models...';
      } else if (modelPollError) {
        field.modelStatus.textContent = modelPollError;
      } else if (polledCacheKey === currentPollKey() && modelPollNote) {
        field.modelStatus.textContent = q.trim() ? `${list.length} of ${all.length} models (${modelPollNote})` : modelPollNote;
      } else if (!supportsPoll()) {
        field.modelStatus.textContent = `${list.length} curated preset${list.length === 1 ? '' : 's'} (no live /models route)`;
      } else if (pollReady()) {
        field.modelStatus.textContent = `${list.length} preset${list.length === 1 ? '' : 's'} (ready to poll endpoint)`;
      } else {
        field.modelStatus.textContent = `${list.length} preset${list.length === 1 ? '' : 's'} (set key and endpoint to poll)`;
      }

      field.modelList.replaceChildren();
      if (!list.length) {
        const empty = document.createElement('li');
        empty.className = 'model-empty';
        empty.textContent = q.trim()
          ? `No models matching "${q.trim()}". Press Enter to use it as a custom ID.`
          : (supportsPoll() && pollReady() ? 'No presets. Click Poll endpoint or type a model ID.' : 'No presets yet. Type a model ID or set key + endpoint to poll.');
        field.modelList.append(empty);
        return;
      }
      const curVal = model.value.trim();
      list.forEach((item, idx) => {
        const li = document.createElement('li');
        li.setAttribute('role', 'presentation');
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'model-item';
        b.setAttribute('role', 'option');
        b.setAttribute('aria-selected', item.id === curVal ? 'true' : 'false');
        b.dataset.modelId = item.id;
        b.dataset.idx = String(idx);
        if (idx === activeModelIdx) b.dataset.active = 'true';

        const main = document.createElement('span');
        main.className = 'model-item-main';
        const idSpan = document.createElement('span');
        idSpan.className = 'model-item-id';
        idSpan.textContent = item.id;
        main.append(idSpan);
        const subText = [item.label, item.owner].filter(Boolean).join(' · ');
        if (subText) {
          const subSpan = document.createElement('span');
          subSpan.className = 'model-item-sub';
          subSpan.textContent = subText;
          main.append(subSpan);
        }

        const badge = document.createElement('span');
        badge.className = 'model-badge';
        badge.dataset.src = item.source === 'endpoint' ? 'endpoint' : 'preset';
        badge.textContent = item.source === 'endpoint' ? 'LIVE' : 'PRESET';

        b.append(main, badge);
        b.addEventListener('mousedown', e => e.preventDefault());
        b.addEventListener('click', () => chooseModel(item.id));
        li.append(b);
        field.modelList.append(li);
      });
    }

    function openModelMenu({focusSearch = false, triggerAutoPoll = true} = {}) {
      if (busy) return;
      modelMenuOpen = true;
      field.modelMenu.hidden = false;
      model.setAttribute('aria-expanded', 'true');
      activeModelIdx = -1;
      renderModelMenu();
      if (focusSearch) field.modelSearch.focus();
      if (triggerAutoPoll && field.autoPoll.checked && pollReady() && polledCacheKey !== currentPollKey() && !modelPolling) {
        pollEndpointModels(false);
      }
    }

    function closeModelMenu() {
      if (!modelMenuOpen) return;
      modelMenuOpen = false;
      field.modelMenu.hidden = true;
      model.setAttribute('aria-expanded', 'false');
      activeModelIdx = -1;
    }

    function chooseModel(id) {
      model.value = id;
      field.modelSearch.value = '';
      closeModelMenu();
      onFieldChanged('model');
      model.focus();
    }

    async function pollEndpointModels(force = true) {
      if (modelPolling || busy || !supportsPoll()) return;
      if (!pollReady()) {
        modelPollError = 'Enter an API key (or allow anonymous local server) and a valid endpoint first.';
        renderModelMenu();
        return;
      }
      const cacheKey = currentPollKey();
      if (!force && polledCacheKey === cacheKey && polledModels.length) {
        renderModelMenu();
        return;
      }
      const seq = ++modelPollSeq;
      modelPolling = true;
      modelPollError = '';
      renderModelMenu();
      try {
        const body = {...config()};
        if (current?.id && canReuseSavedKey()) body.id = current.id;
        if (key.value.trim()) body.key = key.value.trim();
        const res = await post('models', body);
        if (seq !== modelPollSeq) return;
        polledModels = Array.isArray(res.models) ? res.models : [];
        polledCacheKey = cacheKey;
        modelPollNote = res.note || `Loaded ${polledModels.length} models.`;
        modelPollError = '';
      } catch (e) {
        if (seq !== modelPollSeq) return;
        modelPollError = e.message || 'Could not poll endpoint for models.';
      } finally {
        if (seq === modelPollSeq) {
          modelPolling = false;
          renderModelMenu();
        }
      }
    }

    function resetModelPollCache() {
      modelPollSeq++;
      modelPolling = false;
      polledModels = [];
      polledCacheKey = '';
      modelPollError = '';
      modelPollNote = '';
      field.modelSearch.value = '';
    }

    function config() {
      const values = {purpose: purpose.value, provider: provider.value, model: model.value, override: override.value};
      if (editableBase()) {
        values.base = field.base.value;
        if (custom() || localPreset()) {
          values.local = field.local.checked;
          values.anonymous = field.anonymous.checked;
        }
      }
      if (customVoice()) values.probe_voice = field.probe_voice.value;
      if (custom()) {
        values.compatibility = field.compatibility.value;
        const enabled = name => !field[name].parentNode.hidden && field[name].checked;
        values.media = ['image', 'audio', 'video'].filter(enabled);
        values.controls = ['temperature', 'instructions', 'speed'].filter(enabled);
      }
      return values;
    }

    function buttons() {
      const saved = current && !dirty;
      const pending = checking || current?.state === 'checking';
      const available = saved && !busy && !pending;
      field.fields.inert = busy;
      field.new.disabled = picker.disabled = busy || !catalog;
      field.refresh.disabled = busy;
      field.save.disabled = busy || !resolved || !field.name.value.trim() || !!saved || pending;
      field.save.hidden = !!saved;
      field.discard.hidden = !dirty;
      field.discard.disabled = busy;
      field.test.hidden = !available || current.state === 'verified';
      field.connect.disabled = !available || !consent.checked || !(current.has_key || current.anonymous);
      field.reach.hidden = current?.format === 'realtime';
      field.cancel.hidden = !pending;
      field.cancel.disabled = busy;
      field.disconnect.hidden = !available || current.state === 'disconnected';
      field.forget.hidden = !available || !current.has_key;
      field.delete.hidden = !available;
      const state = pending ? 'checking' : current?.state || 'untested';
      field.state.dataset.state = dirty ? 'untested' : state;
      field.state.textContent = dirty ? 'Unsaved changes' : states[state];
      updateModelControls();
    }

    function visibility() {
      const showLocal = custom() || localPreset();
      const showService = custom() && !speech();
      const showVoice = customVoice();
      field.endpoint.hidden = !editableBase();
      field.localChecks.hidden = !showLocal;
      field.base.placeholder = preset()?.default_base || 'https://host.example/proxy/v1';
      field.serviceField.hidden = !showService;
      field.voiceField.hidden = !showVoice;
      field.extras.hidden = !showService && !showVoice;
      field.custom.hidden = !custom();
      const google = ['interactions', 'generateContent'].includes(resolved?.format);
      const anthropic = resolved?.format === 'messages';
      for (const name of capabilities) {
        const show = speech() ? ['instructions', 'speed'].includes(name) :
          anthropic ? ['image', 'temperature'].includes(name) :
          ['image', 'audio', 'temperature'].includes(name) || (name === 'video' && google);
        field[name].parentNode.hidden = !show;
      }
      field.credentials.hidden = showLocal && field.anonymous.checked;
      remember.disabled = !catalog.can_remember || !!current?.remembered;
      remember.parentNode.hidden = !catalog.can_remember && !current?.remembered;
      key.placeholder = current?.has_key ? 'Enter a new key to rotate' : 'Paste a key for this destination';
      field.keyHint.textContent = current?.remembered ? 'Remembered. Forget the key before changing destination or purpose.' :
        (current?.has_key ? 'Session key set. Changing the destination or purpose clears it.' : 'Session only by default. Saving does not contact the provider.') +
        (catalog.can_remember ? '' : ' Credential Manager unavailable on this system.');
      updateModelControls();
    }

    function route(value) {
      resolved = value;
      const names = ['auto', ...(value?.choices || [])];
      override.replaceChildren(...names.map(k => option(formatLabel(k), k)));
      override.value = value?.override || 'auto';
      field.formatField.hidden = names.length <= 2;
      field.format.textContent = value ? `Format: ${value.override === 'auto' ? 'Auto (' + formatLabel(value.format) + ')' : formatLabel(value.format)}` : 'Format: Auto';
      field.destination.textContent = value?.destination || 'Enter a model and a valid server address to see the destination.';
      field.support.textContent = value ? (speech() ? 'AI-generated speech. Disclose synthetic voices to listeners.' :
        'Inputs: ' + ['text', ...value.media].join(', ') + '.') : '';
      visibility();
      buttons();
    }

    function resolve() {
      const seq = ++resolution, request = config();
      clearTimeout(timer);
      route(null);
      if (!request.model.trim() || (editableBase() && !request.base.trim())) return;
      timer = setTimeout(async () => {
        try {
          const result = await post('resolve', request);
          if (seq === resolution) route(result.profile);
        } catch (e) {
          if (seq === resolution) issue(e.message);
        }
      }, 180);
    }

    function providerList() {
      provider.replaceChildren(...providers().map(p => option(p.label, p.id)));
    }

    function modelList() {
      const models = preset()?.models || catalog.models[purpose.value]?.[provider.value] || [];
      model.value = models[0] || '';
      resetModelPollCache();
      if (modelMenuOpen) renderModelMenu();
      else updateModelControls();
    }

    function voiceList() {
      const p = preset();
      const voices = p?.voices || [];
      const labels = p?.voice_labels || {};
      field.voiceList.replaceChildren(...voices.map(v => option(labels[v] ? `${labels[v]} (${v})` : v, v)));
    }

    function show(value, notice = '') {
      clearTimeout(timer);
      resolution++;
      closeModelMenu();
      resetModelPollCache();
      current = value;
      dirty = checking = false;
      picker.replaceChildren(...catalog.profiles.map(p => option(`${p.name} (${p.purpose})`, p.id)), option('New profile', ''));
      picker.value = value?.id || '';
      field.notice.textContent = notice;
      field.fields.hidden = false;
      consent.checked = false;
      key.value = '';
      remember.checked = !!value?.remembered;
      field.name.value = value?.name || '';
      purpose.value = value?.purpose || 'agent';
      providerList();
      provider.value = value?.provider || providers()[0]?.id || 'openai';
      const p = preset();
      modelList();
      voiceList();
      if (value) model.value = value.model;
      field.base.value = value ? value.base : (p?.default_base || '');
      field.local.checked = value ? !!value.local : !!p?.default_local;
      field.anonymous.checked = value ? !!value.anonymous : !!p?.default_anonymous;
      field.compatibility.value = value?.compatibility || 'auto';
      field.probe_voice.value = value?.probe_voice || p?.voices?.[0] || 'alloy';
      for (const k of capabilities) field[k].checked = !!value?.media.includes(k) || !!value?.controls.includes(k);
      issue(value?.error);
      route(value);
      if (!value) resolve();
      else {
        field.sample.textContent = speech() ? `Voice: ${value.probe_voice}. Spoken text: "${value.test.text}"` +
          (value.speech_prefix ? '\nInstructions: ' + value.speech_prefix : '') :
          `Prompt: "${value.test.text}" No attachments. Up to ${value.test.max_tokens} output tokens.`;
        field.retention.textContent = (!value.has_key && !value.anonymous ? 'Add a key to connect. ' : '') +
          (value.format !== 'realtime' ? 'Check service sends only an empty HEAD request. It cannot verify inference. ' : '') +
          'No project data is sent in either test. Provider retention rules may still apply.';
      }
    }

    function update(value) {
      const i = catalog.profiles.findIndex(p => p.id === value.id);
      if (i === -1) catalog.profiles.push(value);
      else catalog.profiles[i] = value;
      changed();
    }

    async function reload(id) {
      busy = true;
      buttons();
      try {
        catalog = await post('list');
        show(catalog.profiles.find(x => x.id === id) || catalog.profiles[0]);
      } catch (e) {
        issue(e.message);
      } finally {
        busy = false;
        buttons();
      }
    }

    async function stop() {
      if (!checking && current?.state !== 'checking') return;
      ++probe;
      checking = false;
      const target = current;
      try {
        const {profile} = await post('cancel', selected());
        update(profile);
        if (current === target) {
          current = profile;
          field.notice.textContent = 'Stopped. A sent test may still be billed.';
        }
      } catch (e) {
        if (current === target) issue(e.message);
      } finally {
        buttons();
      }
    }

    async function test(action) {
      if (busy || checking || dirty || (action === 'connect' && !consent.checked)) return;
      const id = ++probe;
      checking = true;
      consent.checked = false;
      issue();
      field.notice.textContent = 'Waiting for the provider. You can stop this check.';
      buttons();
      try {
        const result = await post(action, {...selected(), consent: action === 'connect'});
        if (id !== probe) return;
        update(result.profile);
        show(result.profile);
      } catch (e) {
        if (id !== probe) return;
        await reload(current.id);
        issue(e.message);
        changed();
      } finally {
        if (id === probe) {
          checking = false;
          buttons();
        }
      }
    }

    async function mutate(action) {
      if (busy) return;
      if (action === 'forget' && !confirm('Remove this key from the session and Credential Manager?')) return;
      if (action === 'delete' && !confirm('Delete this profile and remove its key?')) return;
      closeModelMenu();
      busy = true;
      buttons();
      issue();
      try {
        const body = current ? selected() : {};
        if (action === 'save') {
          Object.assign(body, config(), {name: field.name.value, key: key.value, remember: remember.checked});
          key.value = '';
        }
        const result = await post(action, body);
        if (action === 'delete') {
          catalog.profiles = catalog.profiles.filter(p => p.id !== current.id);
          show(catalog.profiles[0], 'Profile deleted.');
          changed();
        } else {
          update(result.profile);
          show(result.profile, {save: 'Saved locally. Connect to verify this model.', disconnect: 'Disconnected.', forget: 'Key removed.'}[action]);
        }
      } catch (e) {
        issue(e.message);
      } finally {
        busy = false;
        buttons();
      }
    }

    async function switchTo(id, refresh = false) {
      if (dirty && !confirm('Discard unsaved profile changes?')) {
        picker.value = current?.id || '';
        return;
      }
      if (checking || current?.state === 'checking') await stop();
      if (refresh) return reload(id);
      show(catalog.profiles.find(p => p.id === id));
      if (!id) field.name.focus();
    }

    function onFieldChanged(k) {
      if (checking || current?.state === 'checking') stop();
      dirty = true;
      consent.checked = false;
      field.notice.textContent = 'Save locally before testing.';
      issue();
      if (['provider', 'purpose', 'base', 'compatibility', 'anonymous', 'override'].includes(k) ||
          (k === 'model' && resolved?.format === 'generateContent')) key.value = '';
      if (['provider', 'purpose', 'base', 'model', 'compatibility'].includes(k)) {
        override.value = 'auto';
        for (const name of capabilities) field[name].checked = false;
      }
      if (k === 'purpose') {
        providerList();
        provider.value = providers()[0]?.id || 'openai';
      }
      if (['provider', 'purpose'].includes(k)) {
        const p = preset();
        modelList();
        voiceList();
        field.base.value = p?.default_base || '';
        field.local.checked = !!p?.default_local;
        field.anonymous.checked = !!p?.default_anonymous;
        remember.checked = !!current?.remembered && !p?.default_anonymous;
        field.probe_voice.value = p?.voices?.[0] || 'alloy';
        field.compatibility.value = 'auto';
        closeModelMenu();
      }
      if (['base', 'compatibility', 'local', 'anonymous', 'key'].includes(k)) {
        modelPollError = '';
        if (k !== 'key') polledCacheKey = '';
      }
      if (k === 'base' && custom()) field.local.checked = false;
      if (k === 'anonymous' && field.anonymous.checked) remember.checked = false;
      if (['provider', 'purpose', 'base', 'model', 'compatibility', 'local', 'override', 'probe_voice'].includes(k)) resolve();
      else { visibility(); buttons(); }
      if (modelMenuOpen) renderModelMenu();
    }

    function moveActive(delta) {
      const items = [...field.modelList.querySelectorAll('.model-item')];
      if (!items.length) return;
      activeModelIdx = (activeModelIdx + delta + items.length) % items.length;
      items.forEach((el, idx) => {
        el.dataset.active = idx === activeModelIdx ? 'true' : 'false';
      });
      items[activeModelIdx].scrollIntoView({block: 'nearest'});
    }

    function onModelKeydown(e) {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (!modelMenuOpen) openModelMenu();
        else moveActive(1);
      } else if (e.key === 'ArrowUp') {
        if (!modelMenuOpen) return;
        e.preventDefault();
        moveActive(-1);
      } else if (e.key === 'Enter' && modelMenuOpen) {
        const active = field.modelList.querySelector('.model-item[data-active=true]');
        if (active) {
          e.preventDefault();
          chooseModel(active.dataset.modelId);
        } else if (e.target === field.modelSearch && field.modelSearch.value.trim()) {
          e.preventDefault();
          chooseModel(field.modelSearch.value.trim());
        } else {
          closeModelMenu();
        }
      } else if (e.key === 'Escape' && modelMenuOpen) {
        e.preventDefault();
        e.stopPropagation();
        closeModelMenu();
        model.focus();
      }
    }

    model.addEventListener('click', () => openModelMenu());
    model.addEventListener('keydown', onModelKeydown);
    field.modelToggle.addEventListener('click', () => {
      if (modelMenuOpen) closeModelMenu();
      else openModelMenu({focusSearch: true});
    });
    field.modelSearch.addEventListener('input', () => {
      activeModelIdx = -1;
      renderModelMenu();
    });
    field.modelSearch.addEventListener('keydown', onModelKeydown);
    field.pollModels.addEventListener('click', () => pollEndpointModels(true));
    field.autoPoll.addEventListener('change', () => {
      saveAutoPoll(field.autoPoll.checked);
      if (field.autoPoll.checked && modelMenuOpen && pollReady() && polledCacheKey !== currentPollKey() && !modelPolling) {
        pollEndpointModels(false);
      }
    });

    document.addEventListener('pointerdown', e => {
      if (!modelMenuOpen) return;
      if (!field.modelWrap.contains(e.target)) closeModelMenu();
    });

    field.fields.addEventListener('input', event => {
      const k = event.target.dataset.c;
      if (!k || k === 'modelSearch' || k === 'autoPoll') return;
      if (k === 'model' && modelMenuOpen) {
        field.modelSearch.value = model.value;
      }
      onFieldChanged(k);
    });

    picker.addEventListener('change', () => switchTo(picker.value));
    field.new.addEventListener('click', () => switchTo(''));
    field.refresh.addEventListener('click', () => switchTo(current?.id, true));
    field.discard.addEventListener('click', () => show(current));
    field.cancel.addEventListener('click', stop);
    consent.addEventListener('change', buttons);
    for (const k of ['connect', 'reach']) field[k].addEventListener('click', () => test(k));
    for (const k of ['save', 'forget', 'disconnect', 'delete']) field[k].addEventListener('click', () => mutate(k));
    return reload();
  }
  window.Connections = {mount, profiles};
})();
