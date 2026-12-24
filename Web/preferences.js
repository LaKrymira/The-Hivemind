'use strict';
(() => {
 const ACCENTS = {
  honey: { label: '蜂蜜金', accent: '#d28a1d', soft: 'rgba(210,138,29,.14)' },
  mint: { label: '薄荷绿', accent: '#16946c', soft: 'rgba(22,148,108,.14)' },
  iris: { label: '蓝紫色', accent: '#5a5be4', soft: 'rgba(90,91,228,.14)' }
 };
 const TABS = [
  ['general', '协作与外观'],
  ['local', '本地模型'],
  ['dsh', 'DeepSeek Harness'],
  ['updates', '软件更新']
 ];
 const LOCAL_PRESETS = [
  { id: 'ollama', label: 'Ollama', url: 'http://127.0.0.1:11434/v1' },
  { id: 'lmstudio', label: 'LM Studio', url: 'http://127.0.0.1:1234/v1' },
  { id: 'llamacpp', label: 'llama.cpp', url: 'http://127.0.0.1:8080/v1' },
  { id: 'custom', label: '自定义', url: '' }
 ];
 const DEFAULT_LOCAL_URL = LOCAL_PRESETS[0].url;

 function defaultPreferences() {
  return {
   supervisorOnly: true,
   privateMode: false,
   accent: 'honey',
   compact: false,
   local: {
    enabled: false,
    baseURL: DEFAULT_LOCAL_URL,
    model: '',
    context: 0
   },
   dsh: {
    enabled: false,
    path: '',
    model: ''
   }
  };
 }

 function normalizeContext(value) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
 }

 function normalizePreferences(raw) {
  const base = defaultPreferences();
  const src = raw && typeof raw === 'object' ? raw : {};
  const local = src.local && typeof src.local === 'object' ? src.local : {};
  const dsh = src.dsh && typeof src.dsh === 'object' ? src.dsh : {};
  const accent = Object.prototype.hasOwnProperty.call(ACCENTS, src.accent) ? src.accent : base.accent;
  const baseURL = typeof local.baseURL === 'string' ? local.baseURL.trim() : base.local.baseURL;
  return {
   supervisorOnly: src.supervisorOnly !== false,
   privateMode: !!src.privateMode,
   accent,
   compact: !!src.compact,
   local: {
    enabled: !!local.enabled,
    baseURL: baseURL || base.local.baseURL,
    model: typeof local.model === 'string' ? local.model.trim() : '',
    context: normalizeContext(local.context)
   },
   dsh: {
    enabled: !!dsh.enabled,
    path: typeof dsh.path === 'string' ? dsh.path.trim() : '',
    model: typeof dsh.model === 'string' ? dsh.model.trim() : ''
   }
  };
 }

 function ensureInitialPreferences() {
  if (typeof S === 'object' && S !== null) {
   if(!S.preferences)S.preferences = defaultPreferences();
  }
 }

 function isLoopbackBaseURL(raw) {
  const text = String(raw || '').trim();
  if (!text) return false;
  try {
   const parsed = new URL(text);
   if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false;
   if(parsed.username||parsed.password||parsed.search||parsed.hash||parsed.port==='0')return false;
   return /^https?:\/\/(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]+)?(?:\/[a-z0-9._~-]*)*$/i.test(text)
     &&!text.split('/').some(part=>part==='.'||part==='..');
  } catch {
   return false;
  }
 }

 function isValidAbsolutePath(raw) {
  const text = String(raw || '').trim();
  if (!text) return true;
  if (onWindows()) {
   // The engine verifies the actual npm package. Never suggest a shell wrapper.
   if (!/^[a-z]:[\\/]/i.test(text)) return false;
   const parts = text.slice(3).split(/[\\/]/);
   return parts.slice(-2).join('/').toLowerCase() === 'lib/bin.js'
    && parts.every(part => part && !/[. ]$|[\x00-\x1f<>:"|?*]/.test(part));
  }
  if (!text.startsWith('/')) return false;
  return !/[\0\r\n]/.test(text);
 }

 function detectLocalPreset(baseURL) {
  const normalized = String(baseURL || '').trim().replace(/\/+$/, '');
  const found = LOCAL_PRESETS.find(p => p.url && p.url.replace(/\/+$/, '') === normalized);
  return found ? found.id : 'custom';
 }

 function cloneDraft(pref) {
  const norm = normalizePreferences(pref);
  return {
   supervisorOnly: norm.supervisorOnly,
   privateMode: norm.privateMode,
   accent: norm.accent,
   compact: norm.compact,
   local: { ...norm.local },
   dsh: { ...norm.dsh }
  };
 }

 let serial=0;
 const state = {
  tab: 'general',
  draft: defaultPreferences(),
  localPreset: 'ollama',
  saving: false,
  saveFeedback: null,
  testing: { local: false, dsh: false },
  testResult: { local: null, dsh: null },
  models: { local: [], dsh: [] },
  fieldErrors: { localURL: '', dshPath: '' }
 };

 function iconSvg(name, size = 15) {
  return typeof ico === 'function' ? ico(name, size) : '';
 }

 function escapeHtml(value) {
  return typeof h === 'function'
   ? h(value)
   : String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
 }

 function escapeAttr(value) {
  return escapeHtml(value).replace(/\n/g, '&#10;');
 }

 function renderSwitch(id, checked, label) {
  return `<label class="prefSwitch" for="${id}">
   <input id="${id}" class="prefSwitchInput" type="checkbox" role="switch" aria-label="${escapeAttr(label)}" ${checked ? 'checked' : ''}>
   <span class="prefSwitchTrack" aria-hidden="true"><span class="prefSwitchThumb"></span></span>
  </label>`;
 }

 function renderStatusBanner(status, fallbackPendingText) {
  if (!status && !fallbackPendingText) return '';
  if (fallbackPendingText) {
   return `<div class="prefStatus pending" role="status" aria-live="polite">
    <div class="prefStatusHead">${iconSvg('clock', 14)}<span>${escapeHtml(fallbackPendingText)}</span></div>
   </div>`;
  }
  const cls = status.ok ? 'ok' : 'err';
  const icon = status.ok ? 'check' : 'failed';
  const head = status.ok ? '连接正常' : '检查未通过';
  return `<div class="prefStatus ${cls}" role="${status.ok ? 'status' : 'alert'}" aria-live="polite">
   <div class="prefStatusHead">${iconSvg(icon, 14)}<span>${head}</span></div>
   <div>${escapeHtml(status.detail || '')}</div>
  </div>`;
 }

 function renderGeneralTab() {
  const d = state.draft;
  const accentsHtml = Object.entries(ACCENTS).map(([key, item]) => {
   const active = d.accent === key;
   return `<button type="button" class="prefAccentOption" role="radio" aria-checked="${active}" data-pref-act="accent" data-pref-val="${key}">
    <span class="prefSwatch ${key}" aria-hidden="true"></span><span>${escapeHtml(item.label)}</span>
   </button>`;
  }).join('');

  return `<div class="prefStack" role="tabpanel" id="prefPanel-general" aria-labelledby="prefTab-general">
   <div class="prefCard">
    <div class="prefRow">
     <div class="prefRowText">
      <div class="prefRowTitle">强调色</div>
      <div class="prefRowDesc">调整主按钮、激活高亮与焦点的主题色彩。</div>
     </div>
    </div>
    <div class="prefAccentSeg" role="radiogroup" aria-label="强调色">${accentsHtml}</div>
    <div class="prefRow">
     <div class="prefRowText">
      <div class="prefRowTitle">紧凑模式</div>
      <div class="prefRowDesc">收紧工作台顶栏、面板与对话行距，适合较小窗口布局。</div>
     </div>
     ${renderSwitch('prefCompact', d.compact, '紧凑模式')}
    </div>
   </div>
   <div class="prefCard">
    <div class="prefRow">
     <div class="prefRowText">
      <div class="prefRowTitle">仅主管对接</div>
      <div class="prefRowDesc">Supervisor 拆分、验收并答复。组员负责实施、审查和起草，过程折叠在主对话里。</div>
     </div>
     ${renderSwitch('prefSupervisorOnly', d.supervisorOnly, '仅主管对接')}
    </div>
    <div class="prefRow">
     <div class="prefRowText">
      <div class="prefRowTitle">临时协作</div>
      <div class="prefRowDesc">${onWindows()?'Codex 使用临时会话，保留工作台历史和原有专属会话。Antigravity 不参与临时协作。':'Codex 与 Claude Cage 使用临时会话，不向已绑定窗口投递。Antigravity 与外部成员不参与。保留工作台历史，不删除原有会话。'}</div>
     </div>
     ${renderSwitch('prefPrivateMode', d.privateMode, '临时协作')}
    </div>
   </div>
  </div>`;
 }

 function renderModelSelector(provider, currentModel, selectId) {
  const list = state.models[provider] || [];
  if (!list.length) return '';
  const options = `<option value="">从检测结果选择模型…</option>` +
   list.map(m => `<option value="${escapeAttr(m)}" ${m === currentModel ? 'selected' : ''}>${escapeHtml(m)}</option>`).join('');
  const chips = list.slice(0, 8).map(m =>
   `<button type="button" class="prefModelChip ${m === currentModel ? 'active' : ''}" data-pref-act="pick-model" data-pref-provider="${provider}" data-pref-val="${escapeAttr(m)}">${escapeHtml(m)}</button>`
  ).join('');
  return `<div class="prefModelPickRow">
   <select id="${selectId}" aria-label="检测到的模型列表">${options}</select>
   <div class="prefModelChips">${chips}</div>
  </div>`;
 }

 function credentialRow(provider) {
  const ready=S.preferences?.credentials?.[provider];
  const version=provider==='dsh'&&S.preferences?.dshVersion?'dsh '+escapeHtml(S.preferences.dshVersion)+' · ':'';
  return `<div class="prefActionBar prefCredential"><button type="button" class="soft" data-pref-act="credential" data-pref-val="${provider}">
   ${iconSvg('lock',14)}${ready?'管理密钥':'设置密钥'}</button>
   <span class="prefFieldHint">${version}${ready?'已录入 · 仅本次启动有效':provider==='dsh'?'需 API Key · 仅本次启动有效':'可选 · 仅本次启动有效'}</span></div>`;
 }
 function renderLocalTab() {
  const l = state.draft.local;
  const presetsHtml = LOCAL_PRESETS.map(p => {
   const selected = state.localPreset === p.id;
   return `<button type="button" class="prefSegBtn" role="radio" aria-checked="${selected}" data-pref-act="local-preset" data-pref-val="${p.id}">${escapeHtml(p.label)}</button>`;
  }).join('');

  const statusHtml = state.testing.local
   ? renderStatusBanner(null, '正在检索本地服务可用模型，不会发送任务…')
   : renderStatusBanner(state.testResult.local, '');

  const urlError = state.fieldErrors.localURL
   ? `<div class="prefInlineError" role="alert">${escapeHtml(state.fieldErrors.localURL)}</div>`
   : '';

  return `<div class="prefStack" role="tabpanel" id="prefPanel-local" aria-labelledby="prefTab-local">
   <div class="prefCard">
    <div class="prefRow">
     <div class="prefRowText">
      <div class="prefRowTitle">启用本地模型</div>
      <div class="prefRowDesc">连接本机 OpenAI 兼容推理接口（Ollama、LM Studio、llama.cpp 等）。</div>
     </div>
     ${renderSwitch('prefLocalEnabled', l.enabled, '启用本地模型')}
    </div>
    <div class="prefField">
     <div class="prefFieldLabel"><span>服务预设</span></div>
     <div class="prefSegmented prefPresets" role="radiogroup" aria-label="本地服务预设">${presetsHtml}</div>
    </div>
    <div class="prefField">
     <label class="prefFieldLabel" for="prefLocalBaseURL"><span>接口地址（仅限本机环回 baseURL）</span></label>
     <input id="prefLocalBaseURL" class="prefInputMono" type="url" maxlength="240" value="${escapeAttr(l.baseURL)}" placeholder="http://127.0.0.1:11434/v1" spellcheck="false" autocomplete="off">
     ${urlError}
     <div class="prefFieldHint">支持 <code>127.0.0.1</code>、<code>localhost</code> 或 <code>[::1]</code> 地址，通常以 <code>/v1</code> 结尾。</div>
    </div>
    <div class="prefGrid2">
     <div class="prefField">
      <label class="prefFieldLabel" for="prefLocalModel"><span>模型 ID</span></label>
      <input id="prefLocalModel" class="prefInputMono" type="text" maxlength="160" value="${escapeAttr(l.model)}" placeholder="如 qwen2.5-coder:14b" spellcheck="false" autocomplete="off">
      <div id="prefLocalModelsBox">${renderModelSelector('local', l.model, 'prefLocalModelSelect')}</div>
     </div>
     <div class="prefField">
      <label class="prefFieldLabel" for="prefLocalContext"><span>上下文上限（选填）</span></label>
      <input id="prefLocalContext" type="number" min="0" step="1024" value="${l.context || 0}" placeholder="0">
      <div class="prefFieldHint">Token 上限，<code>0</code> 代表未知。</div>
     </div>
    </div>
    <div class="prefActionBar">
     <button type="button" class="soft" data-pref-act="test-local" ${state.testing.local ? 'disabled' : ''}>${iconSvg('retry', 14)}<span>${state.testing.local ? '检查中…' : '测试连接'}</span></button>
     <span class="prefFieldHint">只检索模型列表，不发任务</span>
    </div>
    <div id="prefLocalStatusBox">${statusHtml}</div>
    ${credentialRow('local')}
   </div>
   <div class="prefNote">
    ${iconSvg('info', 15)}
    <span>本地模型只接收派工文字，不自动读写项目文件。</span>
   </div>
  </div>`;
 }

 function renderDshTab() {
  const dsh = state.draft.dsh;
  const statusHtml = state.testing.dsh
   ? renderStatusBanner(null, '正在检查官方 dsh 命令与可用状态，不会发送任务…')
   : renderStatusBanner(state.testResult.dsh, '');
  const pathError = state.fieldErrors.dshPath
   ? `<div class="prefInlineError" role="alert">${escapeHtml(state.fieldErrors.dshPath)}</div>`
   : '';

  return `<div class="prefStack" role="tabpanel" id="prefPanel-dsh" aria-labelledby="prefTab-dsh">
   <div class="prefCard">
    <div class="prefRow">
     <div class="prefRowText">
      <div class="prefRowTitle">启用 DeepSeek Harness</div>
      <div class="prefRowDesc">使用本机官方 <code>dsh</code> 命令提供推理能力。</div>
     </div>
     ${renderSwitch('prefDshEnabled', dsh.enabled, '启用 DeepSeek Harness')}
    </div>
    <div id="prefBalance">${balancePanel(true)}</div>
    <div class="prefRowDesc">向官方 <code>api.deepseek.com</code> 查询余额，不消耗推理额度。余额和 API Key 仅在本次启动期间使用。</div>
    ${credentialRow('dsh')}
   </div>
   <div class="prefCard">
    <div class="prefField">
     <label class="prefFieldLabel" for="prefDshPath"><span>绝对路径（选填）</span></label>
     <input id="prefDshPath" class="prefInputMono" type="text" maxlength="320" value="${escapeAttr(dsh.path)}" placeholder="${onWindows()?'留空自动查找，或输入官方包中 lib\\bin.js 的路径':'留空自动查找官方 dsh 命令'}" spellcheck="false" autocomplete="off">
     ${pathError}
     <div class="prefFieldHint">留空会查找本机的官方 npm 包。${onWindows()?'也可指定 <code>@deepseek-ai\\dsh\\lib\\bin.js</code> 的完整路径，不接受 .cmd 脚本。':'也可指定 <code>dsh</code> 或 <code>lib/bin.js</code> 的绝对路径。'}</div>
    </div>
    <div class="prefField">
     <label class="prefFieldLabel" for="prefDshModel"><span>模型（选填）</span></label>
     <input id="prefDshModel" class="prefInputMono" type="text" maxlength="160" value="${escapeAttr(dsh.model)}" placeholder="默认 deepseek-flash" spellcheck="false" autocomplete="off">
     <div id="prefDshModelsBox">${renderModelSelector('dsh', dsh.model, 'prefDshModelSelect')}</div>
    </div>
    <div class="prefActionBar">
     <button type="button" class="soft" data-pref-act="test-dsh" ${state.testing.dsh ? 'disabled' : ''}>${iconSvg('retry', 14)}<span>${state.testing.dsh ? '检查中…' : '测试连接'}</span></button>
     <span class="prefFieldHint">只检查 dsh 或检索模型，不发任务</span>
    </div>
    <div id="prefDshStatusBox">${statusHtml}</div>
   </div>
   <div class="prefNote">
    ${iconSvg('lock', 15)}
    <span>API Key 在系统安全输入框中录入。派工文字将发送给 DeepSeek，不自动读写项目文件。</span>
   </div>
  </div>`;
 }

 function renderUpdatesTab() {
  return `<div class="prefStack" role="tabpanel" id="prefPanel-updates" aria-labelledby="prefTab-updates">
   <div class="prefCard">
    <div class="prefRow prefUpdateHead">
     <strong><span>${bee(-1)}</span>The Hivemind</strong>
     <button type="button" class="soft" id="prefCheckUpdate" data-pref-act="check-update">${iconSvg('retry',14)}<span></span></button>
    </div>
    <dl class="prefVersions">
     <div><dt>当前版本</dt><dd id="prefCurrentVersion"></dd></div>
     <div><dt id="prefLatestLabel"></dt><dd id="prefLatestVersion"></dd></div>
     <div><dt>上次成功检查</dt><dd id="prefUpdateTime"></dd></div>
    </dl>
    <div class="prefRow prefUpdateResult">
     <div id="prefUpdateStatus" role="status" aria-live="polite" aria-atomic="true"></div>
     <button type="button" class="soft" id="prefOpenRelease" data-pref-act="open-release" title="在浏览器中打开 GitHub 发布页" hidden>${iconSvg('web',14)}查看发布页</button>
    </div>
   </div>
   <div class="prefCard">
    <div class="prefRow">
     <div class="prefRowText">
      <label class="prefRowTitle" for="prefAutoUpdate">自动检查更新</label>
      <div class="prefRowDesc" id="prefUpdateHelp">启动或回到前台时向 GitHub 查询新版本，成功后 24 小时内不再自动检查。<br>开关自动保存。发现新版时只提醒，不会自动下载或安装。</div>
     </div>
     ${renderSwitch('prefAutoUpdate', S.appUpdate?.automatic, '自动检查更新')}
    </div>
   </div>
  </div>`;
 }

 // Update only the live values. A check may finish while a different form is being edited.
 function refreshUpdateCard() {
  const card = $('prefPanel-updates');
  if (!card) return;
  const u = S.appUpdate;
  const checking = u?.status === 'checking', failed = u?.status === 'error';
  const previous = u?.latest && (checking || failed);
  const status = !u ? '版本信息暂不可用' : failed ? u.detail || '检查失败，请稍后重试。'
   : checking ? '正在检查更新…' : u.available ? '有新版本可用'
   : u.status === 'current' ? '已是最新稳定版' : u.status === 'ahead' ? '当前版本高于最新稳定版' : '尚未检查更新';
  const toggle = $('prefAutoUpdate'), check = $('prefCheckUpdate');
  toggle.checked = !!u?.automatic;
  toggle.disabled = !u;
  toggle.setAttribute('aria-describedby','prefUpdateHelp');
  // aria-disabled keeps the keyboard focus on the same button during the request.
  check.setAttribute('aria-disabled', String(!u || checking));
  check.querySelector('span').textContent = checking ? '检查中…' : failed ? '重新检查' : '检查更新';
  $('prefCurrentVersion').textContent = u?.current || '—';
  $('prefLatestLabel').textContent = previous ? '上次查到的稳定版' : '最新稳定版';
  $('prefLatestVersion').textContent = u?.latest || '—';
  $('prefUpdateTime').textContent = at(u?.checkedAt, true) || '暂无记录';
  $('prefOpenRelease').hidden = !u?.available;
  const result = $('prefUpdateStatus');
  result.dataset.status = u?.status || 'idle';
  if (result.textContent !== status) result.textContent = status;
 }

 let lastUpdate;
 function refreshAppUpdate(incremental = false) {
  const u = S.appUpdate, badge = $('updateBadge');
  // Full workbench snapshots repeat the same values. An explicit reply must
  // still reconcile the switch when saving a new value fails.
  if (!incremental && (u === lastUpdate || (u && lastUpdate &&
   ['automatic','available','current','latest','status','checkedAt','detail'].every(k => u[k] === lastUpdate[k])))) return;
  lastUpdate = u;
  badge.hidden = !u?.available;
  if (u?.available) {
   dom('updateBadge', iconSvg('arrow',14) + '<span class="clip">新版 ' + escapeHtml(u.latest) + '</span>');
   badge.title = (['checking','error'].includes(u.status) ? '上次发现新版 ' : '发现新版 ') + u.latest + ' · 查看软件更新';
   badge.setAttribute('aria-label', badge.title);
  }
  if (ui.dialog !== 'preferences') return;
  $('prefTab-updates').hidden = !u && state.tab !== 'updates';
  refreshUpdateCard();
 }

 function canShowTab(id) {
  return id !== 'updates' || !!S.appUpdate || (ui.dialog === 'preferences' && state.tab === 'updates');
 }

 function renderTabs() {
  return `<div class="prefSegmented" role="tablist" aria-label="个性化设置分类">
   ${TABS.map(([id, label]) => `<button type="button" class="prefSegBtn" role="tab" id="prefTab-${id}" aria-selected="${state.tab === id}" aria-controls="prefPanel-${id}" tabindex="${state.tab === id ? '0' : '-1'}" data-pref-act="tab" data-pref-val="${id}" ${canShowTab(id) ? '' : 'hidden'}>${escapeHtml(label)}</button>`).join('')}
  </div>`;
 }

 function renderSaveFeedback() {
  if (!state.saveFeedback) return '';
  const f = state.saveFeedback;
  return `<div class="prefStatus ${f.ok ? 'ok' : 'err'}" role="alert" aria-live="assertive">
   <div class="prefStatusHead">${iconSvg(f.ok ? 'check' : 'failed', 14)}<span>${f.ok ? '已保存' : '保存失败'}</span></div>
   <div>${escapeHtml(f.detail || '')}</div>
  </div>`;
 }

 function renderBody() {
  const panel = state.tab === 'local' ? renderLocalTab() : state.tab === 'dsh' ? renderDshTab()
   : state.tab === 'updates' ? renderUpdatesTab() : renderGeneralTab();
  return `<div id="prefRoot" data-pref-tab="${state.tab}">
   ${renderTabs()}
   <div id="prefBody">${panel}</div>
   <div id="prefSaveFeedback">${renderSaveFeedback()}</div>
  </div>`;
 }

 function hasChanges() {
  return JSON.stringify(buildPayloadPreferences())!==JSON.stringify(cloneDraft(S.preferences));
 }

 function sourcesLabel() {
  return hasChanges()?'保存并选择 Agent':'选择接入的 Agent';
 }

 function syncSourcesButton() {
  if (ui.dialog !== 'preferences') return;
  const button = $('prefSources');
  if (button) {
   button.disabled=state.saving||S.busy||S.configuring;
   const label=sourcesLabel();
   if(button.textContent!==label)button.textContent=label;
  }
 }

 function renderFooter() {
  if (state.tab === 'updates' && !hasChanges() && !state.saving) {
   return '<button type="button" class="primary" data-act="dismiss">完成</button>';
  }
  const cancelMarkup = typeof cancelBtn === 'function' ? cancelBtn() : '<button type="button" class="soft" data-act="dismiss">取消</button>';
  return `<button class="soft" id="prefSources" data-pref-act="sources" type="button" ${state.saving||S.busy||S.configuring?'disabled':''}>${sourcesLabel()}</button><span class="prefScopeNote"></span>${cancelMarkup}<button type="button" class="primary" data-pref-act="save" ${state.saving ? 'disabled' : ''}>${state.saving ? '正在保存…' : '保存'}</button>`;
 }

 function refreshModalBody() {
  const content = $('modalContent');
  if (!content || ui.dialog !== 'preferences') return;
  content.innerHTML = renderBody();
  refreshUpdateCard();
  const foot = document.querySelector('#overlay .modal.prefModal .modalFoot');
  if (foot) foot.innerHTML = renderFooter();
 }

 function refreshTestSection(provider) {
  if (ui.dialog !== 'preferences') return;
  if (provider === 'local' && state.tab === 'local') {
   const statusBox = $('prefLocalStatusBox');
   if (statusBox) {
    statusBox.innerHTML = state.testing.local
     ? renderStatusBanner(null, '正在检索本地服务可用模型，不会发送任务…')
     : renderStatusBanner(state.testResult.local, '');
   }
   const modelsBox = $('prefLocalModelsBox');
   if (modelsBox) modelsBox.innerHTML = renderModelSelector('local', state.draft.local.model, 'prefLocalModelSelect');
   const btnEl = document.querySelector('#prefRoot [data-pref-act="test-local"]');
   if (btnEl) {
    btnEl.disabled = state.testing.local;
    btnEl.innerHTML = `${iconSvg('retry', 14)}<span>${state.testing.local ? '检查中…' : '测试连接'}</span>`;
   }
  } else if (provider === 'dsh' && state.tab === 'dsh') {
   const statusBox = $('prefDshStatusBox');
   if (statusBox) {
    statusBox.innerHTML = state.testing.dsh
     ? renderStatusBanner(null, '正在检查官方 dsh 命令与可用状态，不会发送任务…')
     : renderStatusBanner(state.testResult.dsh, '');
   }
   const modelsBox = $('prefDshModelsBox');
   if (modelsBox) modelsBox.innerHTML = renderModelSelector('dsh', state.draft.dsh.model, 'prefDshModelSelect');
   const btnEl = document.querySelector('#prefRoot [data-pref-act="test-dsh"]');
   if (btnEl) {
    btnEl.disabled = state.testing.dsh;
    btnEl.innerHTML = `${iconSvg('retry', 14)}<span>${state.testing.dsh ? '检查中…' : '测试连接'}</span>`;
   }
  }
 }

 function refreshSaveControls() {
  if (ui.dialog !== 'preferences') return;
  syncSourcesButton();
  const feedbackEl = $('prefSaveFeedback');
  if (feedbackEl) feedbackEl.innerHTML = renderSaveFeedback();
  const saveBtn = document.querySelector('#overlay .modal.prefModal [data-pref-act="save"]');
  if (saveBtn) {
   saveBtn.disabled = state.saving;
   saveBtn.textContent = state.saving ? '正在保存…' : '保存';
  }
 }

 function buildPayloadPreferences() {
  const d = state.draft;
  const rawBase = String(d.local.baseURL || '').trim();
  return {
   supervisorOnly: d.supervisorOnly !== false,
   privateMode: !!d.privateMode,
   accent: Object.prototype.hasOwnProperty.call(ACCENTS, d.accent) ? d.accent : 'honey',
   compact: !!d.compact,
   local: {
    enabled: !!d.local.enabled,
    baseURL: rawBase || DEFAULT_LOCAL_URL,
    model: String(d.local.model || '').trim(),
    context: normalizeContext(d.local.context)
   },
   dsh: {
    enabled: !!d.dsh.enabled,
    path: String(d.dsh.path || '').trim(),
    model: String(d.dsh.model || '').trim()
   }
  };
 }

 function validateLocalURL(requireNonEmpty) {
  const raw = String(state.draft.local.baseURL || '').trim();
  if (!raw && !requireNonEmpty) {
   state.fieldErrors.localURL = '';
   return true;
  }
  if (!isLoopbackBaseURL(raw)) {
   state.fieldErrors.localURL = '仅支持本机环回地址（如 http://127.0.0.1:11434/v1、localhost 或 [::1]）。';
   return false;
  }
  state.fieldErrors.localURL = '';
  return true;
 }

 function validateDshPath() {
  const raw = String(state.draft.dsh.path || '').trim();
  if (!isValidAbsolutePath(raw)) {
   state.fieldErrors.dshPath = onWindows()
    ? '请填写含盘符的官方 dsh 路径，以 lib\\bin.js 结尾，或留空自动查找。'
    : '请填写以 / 开头的绝对路径，或留空自动查找官方 dsh。';
   return false;
  }
  state.fieldErrors.dshPath = '';
  return true;
 }

 function handleTest(provider) {
  if (provider === 'local') {
   if (!validateLocalURL(true)) {
    state.testResult.local = { ok: false, detail: state.fieldErrors.localURL };
    refreshModalBody();
    $('prefLocalBaseURL')?.focus();
    return;
   }
   state.testing.local = true;
   state.testResult.local = null;
   refreshTestSection('local');
   state.requests.local=String(++serial);
   post('testPreferences', {
    token:state.requests.local,provider: 'local',
    settings: {
     enabled: !!state.draft.local.enabled,
     baseURL: String(state.draft.local.baseURL || '').trim(),
     model: String(state.draft.local.model || '').trim(),
     context: normalizeContext(state.draft.local.context)
    }
   });
  } else if (provider === 'dsh') {
   if (!validateDshPath()) {
    state.testResult.dsh = { ok: false, detail: state.fieldErrors.dshPath };
    refreshModalBody();
    $('prefDshPath')?.focus();
    return;
   }
   state.testing.dsh = true;
   state.testResult.dsh = null;
   refreshTestSection('dsh');
   state.requests.dsh=String(++serial);
   post('testPreferences', {
    token:state.requests.dsh,provider: 'dsh',
    settings: {
     enabled: !!state.draft.dsh.enabled,
     path: String(state.draft.dsh.path || '').trim(),
     model: String(state.draft.dsh.model || '').trim()
    }
   });
  }
 }

 function handleSave() {
  if (state.saving) return;
  if (state.tab === 'updates' && !hasChanges()) return dismiss();
  const localTyped = String(state.draft.local.baseURL || '').trim();
  if (!validateLocalURL(state.draft.local.enabled || !!localTyped)) {
   state.tab = 'local';
   state.saveFeedback = { ok: false, detail: state.fieldErrors.localURL };
   refreshModalBody();
   $('prefLocalBaseURL')?.focus();
   return;
  }
  if (!validateDshPath()) {
   state.tab = 'dsh';
   state.saveFeedback = { ok: false, detail: state.fieldErrors.dshPath };
   refreshModalBody();
   $('prefDshPath')?.focus();
   return;
  }
  state.saveFeedback = null;
  state.saving = true;
  refreshSaveControls();
  post('savePreferences', { preferences: buildPayloadPreferences() });
 }

 function switchTab(nextTab) {
  const validTab = TABS.some(([id]) => id === nextTab && canShowTab(id)) ? nextTab : 'general';
  if (state.tab === validTab) return;
  state.tab = validTab;
  refreshModalBody();
  $('prefTab-' + validTab)?.focus({ preventScroll: true });
 }

 function onModalClick(e) {
  const btnEl = e.target.closest('[data-pref-act]');
  if (!btnEl) return;
  const act = btnEl.dataset.prefAct;
  const val = btnEl.dataset.prefVal || '';
  if (act === 'sources') {
   if(state.saving||S.busy||S.configuring)return;
   if(!hasChanges())return openSources(false);
   handleSave();
   state.sourcesAfterSave=state.saving;
  } else if (act === 'credential') {
   if(state.saving||!['dsh','local'].includes(val))return;
   const key=val==='local'?'baseURL':'path';
   if(!state.draft[val].enabled){toast('请先打开该模型来源',true);return}
   if(!S.preferences?.[val]?.enabled||S.preferences[val][key]!==state.draft[val][key].trim()){
    state.credentialAfterSave=val;
    handleSave();
    if(!state.saving)state.credentialAfterSave='';
   }else post('provideCredential',{provider:val});
  } else if (act === 'tab') {
   switchTab(val);
  } else if (act === 'accent') {
   if (Object.prototype.hasOwnProperty.call(ACCENTS, val)) {
    state.draft.accent = val;
    refreshModalBody();
    document.querySelector(`#prefRoot [data-pref-act="accent"][data-pref-val="${val}"]`)?.focus({ preventScroll: true });
   }
  } else if (act === 'local-preset') {
   state.localPreset = val;
   const preset = LOCAL_PRESETS.find(p => p.id === val);
   if (preset && preset.url) {
    state.draft.local.baseURL = preset.url;
    state.fieldErrors.localURL = '';
   }
   refreshModalBody();
   if (val === 'custom') $('prefLocalBaseURL')?.focus();
   else document.querySelector(`#prefRoot [data-pref-act="local-preset"][data-pref-val="${val}"]`)?.focus({ preventScroll: true });
  } else if (act === 'pick-model') {
   const provider = btnEl.dataset.prefProvider;
   if (provider === 'local') {
    state.draft.local.model = val;
    if ($('prefLocalModel')) $('prefLocalModel').value = val;
    syncModelPickerSelection('local', val, 'prefLocalModelSelect');
   } else if (provider === 'dsh') {
    state.draft.dsh.model = val;
    if ($('prefDshModel')) $('prefDshModel').value = val;
    syncModelPickerSelection('dsh', val, 'prefDshModelSelect');
   }
  } else if (act === 'test-local') {
   handleTest('local');
  } else if (act === 'test-dsh') {
   handleTest('dsh');
  } else if (act === 'check-update') {
   if (!S.appUpdate || btnEl.getAttribute('aria-disabled') === 'true') return;
   btnEl.setAttribute('aria-disabled','true');
   post('checkUpdate');
  } else if (act === 'open-release') {
   if (S.appUpdate?.available) post('openRelease');
  } else if (act === 'save') {
   handleSave();
  }
 }

 function syncModelPickerSelection(provider, val, selectId) {
  const selectElNode = $(selectId);
  if (selectElNode) {
   const opts = [...selectElNode.options];
   selectElNode.value = opts.some(o => o.value === val) ? val : '';
  }
  const box = $(provider === 'local' ? 'prefLocalModelsBox' : 'prefDshModelsBox');
  if (box) {
   for (const chipEl of box.querySelectorAll('[data-pref-act="pick-model"]')) {
    chipEl.classList.toggle('active', chipEl.dataset.prefVal === val);
   }
  }
 }

 function onModalInput(e) {
  const t = e.target;
  switch (t.id) {
   case 'prefLocalBaseURL':
    state.draft.local.baseURL = t.value;
    state.localPreset = detectLocalPreset(t.value);
    if (state.fieldErrors.localURL && isLoopbackBaseURL(t.value)) {
     state.fieldErrors.localURL = '';
     const err = t.parentElement?.querySelector('.prefInlineError');
     if (err) err.remove();
    }
    for (const btnEl of document.querySelectorAll('#prefRoot [data-pref-act="local-preset"]')) {
     btnEl.setAttribute('aria-checked', String(btnEl.dataset.prefVal === state.localPreset));
    }
    break;
   case 'prefLocalModel':
    state.draft.local.model = t.value;
    if ($('prefLocalModelSelect')) {
     const opts = [...$('prefLocalModelSelect').options];
     $('prefLocalModelSelect').value = opts.some(o => o.value === t.value.trim()) ? t.value.trim() : '';
    }
    break;
   case 'prefLocalContext':
    state.draft.local.context = normalizeContext(t.value);
    break;
   case 'prefDshPath':
    state.draft.dsh.path = t.value;
    if (state.fieldErrors.dshPath && isValidAbsolutePath(t.value)) {
     state.fieldErrors.dshPath = '';
     const err = t.parentElement?.querySelector('.prefInlineError');
     if (err) err.remove();
    }
    break;
   case 'prefDshModel':
    state.draft.dsh.model = t.value;
    if ($('prefDshModelSelect')) {
     const opts = [...$('prefDshModelSelect').options];
     $('prefDshModelSelect').value = opts.some(o => o.value === t.value.trim()) ? t.value.trim() : '';
    }
    break;
  }
 }

 function onModalChange(e) {
  const t = e.target;
  switch (t.id) {
   case 'prefAutoUpdate':
    if (S.appUpdate) post('setAutoUpdate', { enabled: t.checked });
    break;
   case 'prefCompact':
    state.draft.compact = !!t.checked;
    break;
   case 'prefSupervisorOnly':
    state.draft.supervisorOnly = !!t.checked;
    break;
   case 'prefPrivateMode':
    state.draft.privateMode = !!t.checked;
    break;
   case 'prefLocalEnabled':
    state.draft.local.enabled = !!t.checked;
    break;
   case 'prefLocalModelSelect':
    if (t.value) {
     state.draft.local.model = t.value;
     if ($('prefLocalModel')) $('prefLocalModel').value = t.value;
     syncModelPickerSelection('local', t.value, 'prefLocalModelSelect');
    }
    break;
   case 'prefLocalContext': {
    const val = normalizeContext(t.value);
    state.draft.local.context = val;
    t.value = String(val);
    break;
   }
   case 'prefDshEnabled':
    state.draft.dsh.enabled = !!t.checked;
    break;
   case 'prefDshModelSelect':
    if (t.value) {
     state.draft.dsh.model = t.value;
     if ($('prefDshModel')) $('prefDshModel').value = t.value;
     syncModelPickerSelection('dsh', t.value, 'prefDshModelSelect');
    }
    break;
  }
 }

 function onModalKeydown(e) {
  if (!e.isComposing && e.key === 'Enter' && commandKey(e)) {
   e.preventDefault();
   handleSave();
   return;
  }
  const tabEl = e.target.closest('[role="tab"][data-pref-act="tab"]');
  if (!tabEl) return;
  const ids = TABS.map(([id]) => id).filter(canShowTab);
  const idx = ids.indexOf(tabEl.dataset.prefVal);
  if (idx < 0) return;
  let next = -1;
  if (e.key === 'ArrowRight') next = (idx + 1) % ids.length;
  else if (e.key === 'ArrowLeft') next = (idx - 1 + ids.length) % ids.length;
  else if (e.key === 'Home') next = 0;
  else if (e.key === 'End') next = ids.length - 1;
  if (next >= 0) {
   e.preventDefault();
   switchTab(ids[next]);
  }
 }

 function bindModalEvents(modalNode) {
  modalNode.addEventListener('click', onModalClick);
  modalNode.addEventListener('input', onModalInput);
  modalNode.addEventListener('change', onModalChange);
  modalNode.addEventListener('keydown', onModalKeydown);
  for (const name of ['click','input','change']) modalNode.addEventListener(name, syncSourcesButton);
 }

 function applyPreferences(p) {
  if (typeof document === 'undefined') return;
  const norm = normalizePreferences(p || (typeof S === 'object' ? S?.preferences : null));
  const root = document.documentElement;
  const palette = ACCENTS[norm.accent] || ACCENTS.honey;
  root.dataset.accent = norm.accent;
  root.dataset.compact = norm.compact ? 'true' : 'false';
  root.dataset.privateMode = norm.privateMode ? 'true' : 'false';
  root.style.setProperty('--pref-accent', palette.accent);
  root.style.setProperty('--pref-accent-soft', palette.soft);
  root.style.setProperty('--pref-density', norm.compact ? '0.84' : '1');
  root.style.setProperty('--pref-space', norm.compact ? '10px' : '14px');
 }

 function openPreferences(tab = 'general') {
  ensureInitialPreferences();
  const targetTab = TABS.some(([id]) => id === tab && canShowTab(id)) ? tab : 'general';
  if (typeof ui === 'object' && ui.dialog === 'preferences' && $('prefRoot')) {
   switchTab(targetTab);
   return;
  }
  state.tab = targetTab;
  state.credentialAfterSave='';
  state.sourcesAfterSave=false;
  state.requests={};
  state.models={local:[],dsh:['deepseek-flash','deepseek-v4-pro']};
  state.draft = cloneDraft(typeof S === 'object' ? S?.preferences : null);
  state.localPreset = detectLocalPreset(state.draft.local.baseURL);
  state.saving = false;
  state.saveFeedback = null;
  state.testing = { local: false, dsh: false };
  state.testResult = { local: null, dsh: null };
  state.fieldErrors = { localURL: '', dshPath: '' };

  modal('preferences', '个性化设置', renderBody(), renderFooter());
  refreshUpdateCard();
  const modalNode = $('overlay')?.querySelector('.modal');
  if (modalNode) {
   modalNode.classList.add('prefModal');
   bindModalEvents(modalNode);
  }
  $('prefTab-' + targetTab)?.focus({ preventScroll: true });
 }

 function preferencesResult(packet) {
  if (!packet || typeof packet !== 'object') return;
  const op = packet.operation;
  const provider = packet.provider === 'local' || packet.provider === 'dsh' ? packet.provider : '';

  if (op === 'credential') {
   if(packet.ok&&packet.preferences)S.preferences=packet.preferences;
   if(ui.dialog==='preferences')refreshModalBody();
   toast(packet.detail,!packet.ok);return;
  }
  if (op === 'test' && provider) {
   if(ui.dialog!=='preferences'||(packet.token&&packet.token!==state.requests?.[provider]))return;
   state.testing[provider] = false;
   if (Array.isArray(packet.models)) {
    state.models[provider] = packet.models.map(m => String(m ?? '').trim()).filter(Boolean);
   }
   state.testResult[provider] = {
    ok: !!packet.ok,
    detail: String(packet.detail || (packet.ok ? '连接检查通过' : '连接检查失败'))
   };
   refreshTestSection(provider);
   return;
  }

  if (op === 'save') {
   const showSources=state.sourcesAfterSave;
   state.sourcesAfterSave=false;
   state.saving = false;
   if (packet.ok) {
    const nextPrefs = packet.preferences || buildPayloadPreferences();
    if (typeof S === 'object' && S !== null) S.preferences = nextPrefs;
    applyPreferences(nextPrefs);
    state.saveFeedback = null;
    if (ui.dialog==='preferences'&&state.credentialAfterSave){
     const provider=state.credentialAfterSave;state.credentialAfterSave='';
     state.draft=cloneDraft(nextPrefs);refreshModalBody();post('provideCredential',{provider});
    }else if (ui.dialog==='preferences'&&showSources)openSources(false);
    else if (ui.dialog==='preferences')dismiss();
    if (typeof toast === 'function') toast(packet.detail || '个性化设置已保存');
   } else {
    state.credentialAfterSave='';
    state.saveFeedback = {
     ok: false,
     detail: String(packet.detail || '无法保存设置，请检查本机配置后重试。')
    };
    refreshSaveControls();
    if (typeof toast === 'function') toast(state.saveFeedback.detail, true);
   }
  }
 }

 ensureInitialPreferences();
 if (typeof document !== 'undefined') {
  applyPreferences(typeof S === 'object' ? S?.preferences : null);
 }

 window.openPreferences = openPreferences;
 window.applyPreferences = applyPreferences;
 window.preferencesResult = preferencesResult;
 window.refreshAppUpdate = refreshAppUpdate;
})();
