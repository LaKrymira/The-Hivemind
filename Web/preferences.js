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
  ['rates', 'Token 单价'],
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
 const RATE_PROVIDERS = ['codex', 'gravity', 'cage', 'dsh', 'local'];
 const RATE_CURRENCIES = ['USD', 'CNY', 'EUR'];
 const MAX_RATES = 24;
 const RATE_SECRET = /(?:^|[^a-z0-9])(?:sk[-_]|gh[pousr]_|github_pat_|xox[baprs]-|glpat-|hf_|AIza[\w-]{20}|A[KS]IA[a-z0-9]{16}|(?:api[-_]?key|access[-_]?token|password|secret|bearer)[:_\s-])/i;
 const REJECTED_RATE = '疑似密钥，已清除。请重新填写或移除此条单价。';

 function copyRates(rates) {
  return Array.isArray(rates) ? rates.map(({provider, model, currency, input, cached, output}) =>
   ({provider, model, currency, input, cached, output})) : [];
 }

 function defaultPreferences() {
  return {
   supervisorOnly: true,
   dispatchDefaults: dispatchDefaults(null),
   trimInternal: true,
   privateMode: false,
   accent: 'honey',
   compact: false,
   rates: [],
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
   dispatchDefaults: dispatchDefaults(src),
   trimInternal: src.trimInternal !== false,
   privateMode: !!src.privateMode,
   accent,
   compact: !!src.compact,
   rates: Array.isArray(src.rates) ? src.rates : base.rates,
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
   dispatchDefaults: norm.dispatchDefaults,
   trimInternal: norm.trimInternal,
   privateMode: norm.privateMode,
   accent: norm.accent,
   compact: norm.compact,
   rates: copyRates(norm.rates),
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

 function renderDispatchDefaults() {
  const p = state.draft.dispatchDefaults;
  const field = (id, key, label, options) =>
   `<label class="prefField"><span class="prefFieldLabel">${label}</span>
    <select id="${id}" data-dispatch-field="${key}">${options.map(([value, text]) =>
     `<option value="${value ?? ''}" ${value === p[key] ? 'selected' : ''}>${text}</option>`).join('')}</select></label>`;
  return `<section class="prefCard" id="prefDispatchDefaults" aria-labelledby="prefDispatchTitle">
   <div class="prefRow">
    <div class="prefRowText">
     <div class="prefRowTitle" id="prefDispatchTitle">默认分配方式</div>
     <div class="prefRowDesc">新项目沿用以下选项。当前项目在派工时点「记为项目默认」，之后按已选成员直接发送。</div>
    </div>
    <button type="button" class="soft" data-pref-act="reset-dispatch" aria-label="恢复默认分配设置">恢复默认</button>
   </div>
   <div class="prefDispatchGrid">
    ${field('prefDispatchMode', 'mode', '主对话', [['auto','自动派工'],['full','整条流水线']])}
    ${field('prefTeamwork', 'teamwork', '组员分工', [['balanced','按需分工'],['shared','多人协作']])}
    ${field('prefIntent', 'intent', '交付方式', [['','自动判断'],['deliver','交付成果'],['edit','修改文件']])}
    ${field('prefRouter', 'router', '分工负责人', [[true,'优先独立 Router'],[false,'本轮负责人']])}
    ${field('prefHelperLimit', 'helperLimit', '临时子智能体上限', [[null,'跟随 Router'],...helperChoices.map(n=>[n,n||'关闭'])])}
    <label class="prefField"><span class="prefFieldLabel">工作台调用上限（轮）</span>
     <input id="prefCallLimit" type="number" inputmode="numeric" min="0" max="${maxCalls}" step="1" required
      value="${escapeAttr(p.callLimit)}" aria-describedby="prefDispatchHint prefDispatchError"></label>
   </div>
   <div id="prefDispatchError" class="prefInlineError" role="alert"></div>
   <div class="prefRowDesc" id="prefDispatchHint">整条流水线按角色执行，其余选项仅用于自动派工。多人协作需开启“仅主管对接”并有至少两位 Worker 或 Reviewer。助手跟随 Router 时，独立 Router 可用 2 个名额，其他情况关闭。调用上限填 0 沿用 ${maxCalls} 轮。</div>
  </section>`;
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
   ${renderDispatchDefaults()}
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
      <div class="prefRowTitle">自动精简内部记录</div>
      <div class="prefRowDesc">新任务交付后移除本工作间的内部对话正文，保留目标、最终答复、分工和操作回执。失败、待回传和待核实的任务会保留。旧任务可在蜂群设置中单独预览清理。</div>
     </div>
     ${renderSwitch('prefTrimInternal', d.trimInternal, '自动精简内部记录')}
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

 function renderRate(row, index) {
  const prefix = 'prefRate' + index + '-';
  const field = (key, label, placeholder, options) => {
   const attrs = `id="${prefix}${key}" aria-describedby="${prefix}msg" data-rate="${index}" data-rate-field="${key}"`;
   const control = options
    ? `<select ${attrs}>${options.map(v =>
      `<option value="${v}" ${v === row[key] ? 'selected' : ''}>${escapeHtml(aliases[v] || v)}</option>`).join('')}</select>`
    : `<input ${attrs} type="text" value="${escapeAttr(row[key] ?? '')}" placeholder="${placeholder}"
       autocomplete="off" autocapitalize="off" spellcheck="false" ${key === 'model' ? '' : 'inputmode="decimal"'}>`;
   return `<label class="prefField prefRate-${key}"><span class="prefFieldLabel">${label}</span>${control}</label>`;
  };
  return `<fieldset class="prefCard prefRate" aria-label="第 ${index+1} 条单价">
   <div class="prefRateFields">
    ${field('provider', '来源', '', RATE_PROVIDERS.filter(p => supportedSource(p) || p === row.provider))}
    ${field('model', '模型 ID', '留空设为来源默认')}
    ${field('currency', '币种', '', RATE_CURRENCIES)}
    <button type="button" class="soft" data-pref-act="remove-rate" data-pref-val="${index}" aria-label="移除第 ${index+1} 条单价">移除</button>
   </div>
   <div class="prefRateAmounts">
    ${field('input', '输入', '必填')}
    ${field('cached', '缓存输入', '同输入价')}
    ${field('output', '输出', '必填')}
   </div>
   <div class="prefInlineError" role="alert" id="${prefix}msg"></div>
  </fieldset>`;
 }

 function renderRatesTab() {
  const rows = state.draft.rates;
  return `<div class="prefStack" role="tabpanel" id="prefPanel-rates" aria-labelledby="prefTab-rates">
   <div class="prefRowText">
    <div class="prefRowTitle">每百万 Token 的单价</div>
    <div class="prefRowDesc">优先显示服务报告的费用。缺少报告时，依次按精确模型 ID、来源默认单价、内置参考价估算。实际费用以账单为准。</div>
   </div>
   ${rows.map(renderRate).join('')}
   <div class="prefRow prefRateAdd">
    <button type="button" class="soft" data-pref-act="add-rate" ${rows.length >= MAX_RATES ? 'disabled' : ''}>＋ 添加单价</button>
    <span class="prefRowDesc">仅保存在本机 · ${rows.length} / ${MAX_RATES}</span>
   </div>
  </div>`;
 }

 function rateError(index, key, message, focus = false) {
  const prefix = 'prefRate' + index + '-';
  const input = $(prefix + key);
  input.closest('.prefRate').querySelector('[aria-invalid]')?.removeAttribute('aria-invalid');
  $(prefix + 'msg').textContent = message;
  if (message) input.setAttribute('aria-invalid', 'true');
  if (focus) {
   input.focus({preventScroll:true});
   input.closest('.prefRate').scrollIntoView({block:'nearest'});
  }
 }

 function editRate(input) {
  const {rate:index, rateField:key} = input.dataset;
  const row = state.draft.rates[index];
  // Clear accidental key pastes immediately. Null keeps a rejected paste
  // distinct from an intentional blank model (provider-wide pricing).
  const rejected = RATE_SECRET.test(input.value);
  row[key] = rejected ? null : input.value;
  if (rejected) input.value = '';
  rateError(index, key, rejected ? REJECTED_RATE : '');
 }

 function validateRates() {
  const seen = new Set();
  for (const [index, row] of state.draft.rates.entries()) {
   const fail = (key, message) => {
    switchTab('rates');
    rateError(index, key, message, true);
    return false;
   };
   const rejected = Object.keys(row).find(key => row[key] === null);
   if (rejected) return fail(rejected, REJECTED_RATE);
   if (row.model && !/^[A-Za-z0-9_][A-Za-z0-9._:/@+-]{0,199}$/.test(row.model))
    return fail('model', '请填写精确的模型 ID，不能含空格或通配符。留空设为来源默认。');
   const id = row.provider + '/' + row.model;
   if (seen.has(id)) return fail('model', '同一来源和模型只能设置一条单价。请修改或移除重复项。');
   seen.add(id);
   for (const key of ['input', 'cached', 'output']) {
    const value = row[key];
    if (key === 'cached' && value === '') continue;
    if (!/^[0-9]{1,7}(?:\.[0-9]{1,6})?$/.test(value) || Number(value) > 1000000)
     return fail(key, '请输入 0 到 100 万之间的单价，最多保留 6 位小数。');
   }
  }
  return true;
 }

 function changeRateList(removeIndex) {
  const rows = state.draft.rates;
  if (state.saving) return;
  if (removeIndex === undefined) {
   if (rows.length >= MAX_RATES) return;
   const sources = (S.preferences.sources || []).filter(p => RATE_PROVIDERS.includes(p) && supportedSource(p));
   const provider = sources.find(p => !rows.some(r => r.provider === p && r.model === '')) || sources[0] || 'codex';
   rows.push({provider, model:'', currency:'USD', input:'', cached:'', output:''});
  } else {
   rows.splice(removeIndex, 1);
  }
  $('prefBody').innerHTML = renderRatesTab();
  const i = Math.min(removeIndex ?? rows.length - 1, rows.length - 1);
  const target = $('prefRate' + i + '-provider') || document.querySelector('[data-pref-act="add-rate"]');
  target.focus({preventScroll:true});
  (target.closest('.prefRate') || target).scrollIntoView({block:'nearest'});
 }

 function renderModelSelector(provider, currentModel, selectId) {
  const list = state.models[provider] || [];
  if (!list.length) return '';
  const options = `<option value="">从检测结果选择模型…</option>` +
   list.map(m => `<option value="${escapeAttr(m)}" ${m === currentModel ? 'selected' : ''}>${escapeHtml(m)}</option>`).join('');
  if (provider === 'local') {
   // Keep the native picker and its keyboard behavior. The editable field
   // beside it always shows the full selected ID, including manual entries.
   return `<label class="prefLocalPick"><span aria-hidden="true">从列表选 ${iconSvg('chevron',12)}</span>
    <select id="${selectId}" aria-label="选择本机服务返回的模型">${options}</select>
   </label>`;
  }
  const chips = list.slice(0, 8).map(m =>
   `<button type="button" class="prefModelChip ${m === currentModel ? 'active' : ''}" data-pref-act="pick-model" data-pref-provider="${provider}" data-pref-val="${escapeAttr(m)}">${escapeHtml(m)}</button>`
  ).join('');
  return `<div class="prefModelPickRow">
   <select id="${selectId}" aria-label="检测到的模型列表">${options}</select>
   <div class="prefModelChips">${chips}</div>
  </div>`;
 }

 function credentialRow(provider) {
  const changed = provider === 'local' && S.preferences?.local?.baseURL !== state.draft.local.baseURL.trim();
  const saveFirst = provider === 'local' && state.draft.local.enabled && (changed || !S.preferences?.local?.enabled);
  const ready = S.preferences?.credentials?.[provider] && !changed;
  const version=provider==='dsh'&&S.preferences?.dshVersion?'dsh '+escapeHtml(S.preferences.dshVersion)+' · ':'';
  return `<div class="prefActionBar prefCredential"><button type="button" class="soft" data-pref-act="credential" data-pref-val="${provider}">
   ${iconSvg('lock',14)}${saveFirst?'保存并设置密钥':ready?'管理密钥':'设置密钥'}</button>
   <span class="prefFieldHint">${version}${ready?'已录入 · 仅本次启动有效':provider==='dsh'?'需 API Key · 仅本次启动有效':
    changed && S.preferences?.credentials?.local ? '新地址需重新录入 · 仅本次启动有效' : '可选 · 仅本次启动有效'}</span></div>`;
 }
 function renderLocalStatus() {
  if (state.testing.local) return renderStatusBanner(null, '正在读取模型列表，不发送任务…');
  const result = state.testResult.local;
  if (!result) return '';
  const {ok, detail} = result, models = state.models.local;
  const current = state.draft.local.model.trim();
  let help = '';
  if (!ok) {
   if (/HTTP (401|403)|API Key/i.test(detail)) help = '核对服务地址，在下方设置或更新密钥，再点「测试连接」。';
   else if (/HTTP 404|接口|格式无效|内容类型/.test(detail)) help = '核对接口前缀，通常以 /v1 结尾。请去掉末尾的 /models 或 /chat/completions。';
   else if (!state.fieldErrors.localURL && !detail.includes('工作台')) help = '确认本机服务正在运行，核对地址和端口，再点「测试连接」。';
  } else if (!models.length) {
   help = '请先在本机服务中加载模型，再点「测试连接」。';
  } else if (!current) {
   help = '从下方列表选择模型，再点「保存」。';
  } else if (!models.includes(current)) {
   help = '列表中没有当前模型，已保留填写的 ID。请核对或从列表中重新选择。';
  } else if (state.localAuto && models.length === 1) {
   help = '已自动填入唯一的模型，确认后点「保存」。';
  }
  const ready = ok && models.length > 0;
  return `<div class="prefStatus ${ready ? 'ok' : ok ? 'pending' : 'err'}" role="${ok ? 'status' : 'alert'}">
   <div class="prefStatusHead">${iconSvg(ready ? 'check' : ok ? 'info' : 'failed',14)}<span>${escapeHtml(detail)}</span></div>
   ${help ? `<div>${escapeHtml(help)}</div>` : ''}
  </div>`;
 }

 function renderLocalTab() {
  const l = state.draft.local;
  const presetsHtml = LOCAL_PRESETS.map(p => {
   const selected = state.localPreset === p.id;
   return `<button type="button" class="prefSegBtn" role="radio" aria-checked="${selected}" data-pref-act="local-preset" data-pref-val="${p.id}">${escapeHtml(p.label)}</button>`;
  }).join('');

  return `<div class="prefStack" role="tabpanel" id="prefPanel-local" aria-labelledby="prefTab-local">
   <div class="prefCard">
    <div class="prefRow">
     <div class="prefRowText">
      <div class="prefRowTitle">启用本地模型</div>
      <div class="prefRowDesc">仅处理文字，可主控或复核，不能读写项目文件。</div>
     </div>
     ${renderSwitch('prefLocalEnabled', l.enabled, '启用本地模型')}
    </div>
    <div class="prefField">
     <div class="prefFieldLabel"><span>1　启动本机服务，选择预设或填写 OpenAI 兼容地址</span></div>
     <div class="prefSegmented prefPresets" role="radiogroup" aria-label="本地服务预设">${presetsHtml}</div>
    </div>
    <div class="prefField">
     <label class="prefFieldLabel" for="prefLocalBaseURL"><span>2　核对接口地址，点「测试连接」获取模型列表</span></label>
     <div class="prefInputRow">
      <input id="prefLocalBaseURL" class="prefInputMono" type="url" maxlength="240" value="${escapeAttr(l.baseURL)}" placeholder="http://127.0.0.1:11434/v1" aria-describedby="prefLocalHelp" spellcheck="false" autocomplete="off">
      <button type="button" class="soft" data-pref-act="test-local" aria-disabled="${state.testing.local}">${iconSvg('retry', 14)}<span>${state.testing.local ? '检查中…' : '测试连接'}</span></button>
     </div>
     <div class="prefFieldHint" id="prefLocalHelp">仅限 127.0.0.1、localhost 或 [::1]。测试只读取列表，不发送任务。</div>
     <div id="prefLocalStatusBox">${renderLocalStatus()}</div>
    </div>
    <div class="prefGrid2">
     <div class="prefField">
      <label class="prefFieldLabel" for="prefLocalModel"><span>3　选择模型，点「保存」</span></label>
      <div class="prefInputRow">
       <input id="prefLocalModel" class="prefInputMono" type="text" maxlength="200" value="${escapeAttr(l.model)}" placeholder="从列表选择，也可手填模型 ID" spellcheck="false" autocomplete="off">
       <div id="prefLocalModelsBox">${renderModelSelector('local', l.model, 'prefLocalModelSelect')}</div>
      </div>
     </div>
     <div class="prefField">
      <label class="prefFieldLabel" for="prefLocalContext"><span>上下文 Token（0 为未知）</span></label>
      <input id="prefLocalContext" type="number" min="0" step="1024" value="${l.context || 0}" placeholder="0">
     </div>
    </div>
    <div id="prefLocalCredential">${credentialRow('local')}</div>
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

 const PACKAGE_LABELS = {
  'macos-arm64':'macOS · Apple 芯片',
  'win-x64':'Windows x64 · 自带 .NET',
  'win-x64-framework-dependent':'Windows x64 轻量版 · 需系统 .NET'
 };

 function downloadAction(u) {
  const d = u?.download;
  if (!d) return '';
  if (d.status === 'downloading') return 'cancelDownload';
  if (u.available !== true) return '';
  if (d.status === 'verified') return 'revealDownload';
  return d.name && ['ready','error','cancelled'].includes(d.status) ? 'downloadUpdate' : '';
 }

 function packageSize(bytes) {
  if (bytes < 1024) return bytes + ' B';
  const unit = bytes >= 1048576 ? 1048576 : 1024;
  return Number((bytes / unit).toFixed(1)) + (unit === 1024 ? ' KB' : ' MB');
 }

 function refreshDownloadProgress(d) {
  const downloading = d?.status === 'downloading';
  const size = Number.isSafeInteger(d?.size) && d.size > 0 ? d.size : 0;
  const received = Number.isSafeInteger(d?.received) ? Math.max(0,d.received) : 0;
  const percent = size ? Math.min(100, Math.floor(100 * received / size)) : 0;
  const progress = $('prefDownloadProgress');
  progress.hidden = !downloading || !size;
  progress.value = percent;
  $('prefDownloadBytes').textContent = downloading
   ? packageSize(received) + (size ? ' / ' + packageSize(size) + ' · ' + percent + '%' : ' 已下载')
   : size ? packageSize(size) : '';
 }

 function refreshDownload(u) {
  const d = u?.download;
  const section = $('prefDownload'), toggle = $('prefAutoDownload');
  $('prefAutoDownloadRow').hidden = !d;
  const help = d ? '首次接入后，每隔 24 小时在前台查询 GitHub。开关自动保存。' :
   '首次接入后，应用在前台时向 GitHub 查询新版本。检查成功满 24 小时后，在前台自动复查。开关自动保存。发现新版时只提醒，不会自动下载或安装。';
  if ($('prefUpdateHelp').textContent !== help) $('prefUpdateHelp').textContent = help;
  toggle.checked = d?.automatic === true;
  // A previously enabled option can always be revoked, even if checks are paused.
  toggle.disabled = !d || (!u.automatic && !toggle.checked);
  toggle.setAttribute('aria-describedby','prefAutoDownloadHelp prefDownloadScope');
  $('prefAutoDownloadHelp').textContent = u?.automatic ? '发现适用的新版本后自动下载。' :
   toggle.checked ? '自动检查已关闭，自动下载暂停。' : '请先开启自动检查更新。';
  const status = d?.status, downloading = status === 'downloading', checking = status === 'checking';
  section.hidden = !d || !(downloading || checking || (u.available && status !== 'idle'));
  const action = downloadAction(u), button = $('prefDownloadAction');
  button.hidden = !action && !checking;
  button.setAttribute('aria-disabled', String(!action || (u?.status === 'checking' && !downloading)));
  button.classList.toggle('primary', action === 'downloadUpdate');
  button.classList.toggle('soft', action !== 'downloadUpdate');
  const label = checking ? '校验中…' : downloading ? '取消下载' : status === 'verified' ? '显示文件' :
   status === 'ready' ? '下载更新' : '重新下载';
  if (button.textContent !== label) button.textContent = label;
  const messages = {checking:'正在校验 SHA-256…', verified:'已通过 SHA-256 校验。', cancelled:'下载已取消。',
   unavailable:'没有可校验的对应更新包，请查看发布页。', error:'下载失败，请重试或查看发布页。'};
  const detail = d?.detail || messages[status] || '';
  const notice = $('prefDownloadStatus');
  notice.dataset.status = status || 'idle';
  if (notice.textContent !== detail) notice.textContent = detail;
  $('prefDownloadEdition').textContent = PACKAGE_LABELS[d?.edition] || '更新包';
  refreshDownloadProgress(d);
  // Only present a file name and a public digest. The native host owns the path.
  const name = typeof d?.name === 'string' && !/[\\/:?#\x00-\x1f]/.test(d.name) ? d.name : '';
  const hash = /^[a-f0-9]{64}$/i.test(d?.sha256) ? d.sha256 : '';
  $('prefPackageInfo').hidden = !name && !hash;
  if ($('prefDownloadName').textContent !== name) $('prefDownloadName').textContent = name;
  if ($('prefDownloadHash').textContent !== hash) $('prefDownloadHash').textContent = hash;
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
    <section id="prefDownload" aria-label="更新包" hidden>
     <div class="prefRow">
      <div class="prefRowText">
       <b id="prefDownloadEdition" class="prefRowTitle"></b>
       <span id="prefDownloadBytes" class="prefRowDesc"></span>
      </div>
      <button type="button" id="prefDownloadAction" data-pref-act="download-action" aria-describedby="prefDownloadScope" hidden></button>
     </div>
     <progress id="prefDownloadProgress" aria-label="更新包下载进度" value="0" max="100" hidden></progress>
     <div id="prefDownloadStatus" role="status" aria-live="polite" aria-atomic="true"></div>
     <details id="prefPackageInfo"><summary>更新包信息</summary>
      <bdi id="prefDownloadName" dir="ltr"></bdi>
      <code id="prefDownloadHash" aria-label="SHA-256"></code>
     </details>
    </section>
   </div>
   <div class="prefCard">
    <div class="prefRow">
     <div class="prefRowText">
      <label class="prefRowTitle" for="prefAutoUpdate">自动检查更新</label>
      <div class="prefRowDesc" id="prefUpdateHelp"></div>
     </div>
     ${renderSwitch('prefAutoUpdate', S.appUpdate?.automatic, '自动检查更新')}
    </div>
    <div class="prefRow" id="prefAutoDownloadRow" hidden>
     <div class="prefRowText">
      <label class="prefRowTitle" for="prefAutoDownload">自动下载更新</label>
      <div class="prefRowDesc"><span id="prefAutoDownloadHelp"></span><span id="prefDownloadScope">更新包保存在本机独立缓存，校验 SHA-256，不会自动安装或覆盖应用。</span></div>
     </div>
     ${renderSwitch('prefAutoDownload', false, '自动下载更新')}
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
  refreshDownload(u);
 }

 let lastUpdate;
 function refreshAppUpdate(incremental = false) {
  const u = S.appUpdate, badge = $('updateBadge');
  // Progress packets must not replace selections, reset pending controls, or
  // re-announce unchanged release details to assistive technology.
  if (!incremental && u === lastUpdate) return;
  if (u && lastUpdate && !!u.download === !!lastUpdate.download &&
      ['automatic','available','current','latest','status','checkedAt','detail'].every(k => u[k] === lastUpdate[k]) &&
      ['automatic','edition','name','size','status','detail','sha256'].every(k => u.download?.[k] === lastUpdate.download?.[k])) {
   if (u.download?.received !== lastUpdate.download?.received) {
    lastUpdate = u;
    if ($('prefPanel-updates')) refreshDownloadProgress(u.download);
    return;
   }
   // An identical explicit reply can still roll back a failed toggle.
   if (!incremental) return;
  }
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
   : state.tab === 'rates' ? renderRatesTab()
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
   if (statusBox) dom('prefLocalStatusBox', renderLocalStatus());
   const modelsBox = $('prefLocalModelsBox');
   if (modelsBox) modelsBox.innerHTML = renderModelSelector('local', state.draft.local.model, 'prefLocalModelSelect');
   const btnEl = document.querySelector('#prefRoot [data-pref-act="test-local"]');
   if (btnEl) {
    btnEl.setAttribute('aria-disabled', String(state.testing.local));
    btnEl.querySelector('span').textContent = state.testing.local ? '检查中…' : '测试连接';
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
   dispatchDefaults: { ...d.dispatchDefaults },
   trimInternal: d.trimInternal !== false,
   privateMode: !!d.privateMode,
   accent: Object.prototype.hasOwnProperty.call(ACCENTS, d.accent) ? d.accent : 'honey',
   compact: !!d.compact,
   rates: copyRates(d.rates),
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

 function setLocalURL(value) {
  const local = state.draft.local;
  const changed = local.baseURL.trim() !== value.trim();
  local.baseURL = value;
  if (!changed) return;
  if (state.fieldErrors.localURL && state.saveFeedback?.detail === state.fieldErrors.localURL) {
   state.saveFeedback = null;
   refreshSaveControls();
  }
  state.fieldErrors.localURL = '';
  // Invalidate the request even if the user later returns to this address.
  // A tokenless legacy reply is ambiguous after an in-flight switch.
  if (state.testing.local) state.localRequiresToken = true;
  delete state.requests.local;
  state.localTest = null;
  state.testing.local = false;
  state.models.local = [];
  state.testResult.local = null;
  if (state.localAuto) {
   state.localAuto = local.model = '';
   if ($('prefLocalModel')) $('prefLocalModel').value = '';
  }
  dom('prefLocalCredential', credentialRow('local'));
  refreshTestSection('local');
 }

 function chooseLocalModel(value) {
  state.draft.local.model = value;
  state.localAuto = '';
  if (state.localTest) state.localTest.canFill = false;
  const field = $('prefLocalModel');
  if (field && field.value !== value) field.value = value;
  syncModelPickerSelection('local', value.trim(), 'prefLocalModelSelect');
  if ($('prefLocalStatusBox')) dom('prefLocalStatusBox', renderLocalStatus());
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
   if (state.testing.local || state.saving) return;
   if (!validateLocalURL(true)) {
    state.testResult.local = { ok: false, detail: state.fieldErrors.localURL };
    refreshTestSection('local');
    $('prefLocalBaseURL')?.focus();
    return;
   }
   state.testing.local = true;
   state.localTest = {address:state.draft.local.baseURL.trim(), canFill:!state.draft.local.model.trim()};
   state.models.local = [];
   state.testResult.local = null;
   refreshTestSection('local');
   state.requests.local=String(++serial);
   try {
    post('testPreferences', {
     token:state.requests.local,provider: 'local',
     settings: {
      enabled: !!state.draft.local.enabled,
      baseURL: state.localTest.address,
      model: '', // Listing models must also work while a manual ID is incomplete.
      context: normalizeContext(state.draft.local.context)
     }
    });
   } catch {
    preferencesResult({operation:'test',provider:'local',token:state.requests.local,ok:false,
     detail:'工作台暂时无法接收测试，请重新打开设置后重试。'});
   }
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
  if (!Number.isInteger(state.draft.dispatchDefaults.callLimit)) {
   switchTab('general');
   $('prefDispatchError').textContent = `调用上限请输入 0 至 ${maxCalls} 的整数。`;
   $('prefCallLimit').setAttribute('aria-invalid', 'true');
   $('prefCallLimit').focus();
   return;
  }
  if (!validateRates()) return;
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
  } else if (act === 'reset-dispatch') {
   state.draft.dispatchDefaults = dispatchDefaults(null);
   $('prefDispatchDefaults').outerHTML = renderDispatchDefaults();
   document.querySelector('[data-pref-act="reset-dispatch"]').focus({preventScroll:true});
  } else if (act === 'add-rate') {
   changeRateList();
  } else if (act === 'remove-rate') {
   changeRateList(Number(val));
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
    setLocalURL(preset.url);
    state.fieldErrors.localURL = '';
   }
   refreshModalBody();
   if (val === 'custom') $('prefLocalBaseURL')?.focus();
   else document.querySelector(`#prefRoot [data-pref-act="local-preset"][data-pref-val="${val}"]`)?.focus({ preventScroll: true });
  } else if (act === 'pick-model') {
   const provider = btnEl.dataset.prefProvider;
   if (provider === 'local') {
    chooseLocalModel(val);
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
  } else if (act === 'download-action') {
   const action = downloadAction(S.appUpdate);
   if (!action || btnEl.getAttribute('aria-disabled') === 'true') return;
   btnEl.setAttribute('aria-disabled','true');
   post(action);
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
  if (t.id === 'prefCallLimit') {
   const value = readCallLimit(t);
   state.draft.dispatchDefaults.callLimit = value ?? t.value;
   if (value !== null) {
    t.removeAttribute('aria-invalid');
    $('prefDispatchError').textContent = '';
   }
   return;
  }
  if (t.dataset.rateField && t.tagName === 'INPUT') return editRate(t);
  switch (t.id) {
   case 'prefLocalBaseURL':
    setLocalURL(t.value);
    state.localPreset = detectLocalPreset(t.value);
    for (const btnEl of document.querySelectorAll('#prefRoot [data-pref-act="local-preset"]')) {
     btnEl.setAttribute('aria-checked', String(btnEl.dataset.prefVal === state.localPreset));
    }
    break;
   case 'prefLocalModel':
    chooseLocalModel(t.value);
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
  if (t.dataset.dispatchField) {
   const key = t.dataset.dispatchField;
   state.draft.dispatchDefaults[key] = key === 'router' ? t.value === 'true' :
    key === 'helperLimit' ? (t.value ? Number(t.value) : null) : t.value;
   return;
  }
  if (t.dataset.rateField && t.tagName === 'SELECT') return editRate(t);
  switch (t.id) {
   case 'prefAutoUpdate':
    if (S.appUpdate) post('setAutoUpdate', { enabled: t.checked });
    break;
   case 'prefAutoDownload': {
    const enabled = t.checked;
    // Opt-in can immediately start a transfer. Only reflect a persisted choice.
    t.checked = S.appUpdate?.download?.automatic === true;
    if (S.appUpdate?.download && (!enabled || (S.appUpdate.automatic && $('prefAutoUpdate').checked)))
     post('setAutoDownload', {enabled});
    break;
   }
   case 'prefCompact':
    state.draft.compact = !!t.checked;
    break;
   case 'prefTrimInternal':
    state.draft.trimInternal = !!t.checked;
    break;
   case 'prefSupervisorOnly':
    state.draft.supervisorOnly = !!t.checked;
    break;
   case 'prefPrivateMode':
    state.draft.privateMode = !!t.checked;
    break;
   case 'prefLocalEnabled':
    state.draft.local.enabled = !!t.checked;
    dom('prefLocalCredential', credentialRow('local'));
    break;
   case 'prefLocalModelSelect':
    if (t.value) chooseLocalModel(t.value);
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
  state.localRequiresToken = state.testing.local;
  state.localTest = null;
  state.localAuto = '';
  state.models={local:[],dsh:['deepseek-flash','deepseek-v4-pro']};
  state.draft = cloneDraft(typeof S === 'object' ? S?.preferences : null);
  state.initialMode = state.draft.dispatchDefaults.mode;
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

 function saveDispatchDefaults(preset, complete, project=null) {
  const token = 'dispatch-' + (++serial);
  state.dispatchRequest = { token, complete, root:S.root };
  try {
   post('savePreferences', { dispatchDefaults: preset, token, ...project });
  } catch {
   preferencesResult({operation:'dispatch', token, ok:false, detail:'暂时无法保存默认分配设置，请重试。'});
  }
 }

 function preferencesResult(packet) {
  if (!packet || typeof packet !== 'object') return;
  const op = packet.operation;
  const provider = packet.provider === 'local' || packet.provider === 'dsh' ? packet.provider : '';

  if (op === 'dispatch') {
   const request = state.dispatchRequest;
   if (!request || request.token !== packet.token) return;
   delete state.dispatchRequest;
   if (request.root !== S.root) return;
   if (packet.ok && packet.preferences) {
    S.preferences.dispatchDefaults = dispatchDefaults(packet.preferences);
    if (Object.hasOwn(packet.preferences,'projectDispatch')) S.preferences.projectDispatch=packet.preferences.projectDispatch;
    if (Object.hasOwn(packet.preferences,'projectUsesIsolation')) S.preferences.projectUsesIsolation=packet.preferences.projectUsesIsolation;
    if (packet.preferences.dispatchScope) S.preferences.dispatchScope=packet.preferences.dispatchScope;
    composeRecipient(ui.target==='flow'?null:find(ui.target));sendState();
   }
   request.complete(packet);
   return;
  }

  if (op === 'credential') {
   if(packet.ok&&packet.preferences)S.preferences=packet.preferences;
   if (packet.ok && provider === 'local' && state.testResult.local?.ok === false) state.testResult.local = null;
   if(ui.dialog==='preferences')refreshModalBody();
   toast(packet.detail,!packet.ok);return;
  }
  if (op === 'test' && provider) {
   if(ui.dialog!=='preferences'||(packet.token&&packet.token!==state.requests?.[provider]))return;
   if (provider === 'local' && (!state.testing.local || state.localTest?.address !== state.draft.local.baseURL.trim()
    || state.localRequiresToken && !packet.token)) return;
   state.testing[provider] = false;
   if (provider === 'local') {
    const candidates = packet.ok && Array.isArray(packet.models) ? packet.models : [];
    state.models.local = [...new Set(candidates.filter(m => typeof m === 'string').map(m => m.trim()).filter(Boolean))];
    if (state.localTest.canFill && !state.saving && state.models.local.length === 1 && !state.draft.local.model.trim()) {
     state.localAuto = state.draft.local.model = state.models.local[0];
     if ($('prefLocalModel')) $('prefLocalModel').value = state.localAuto;
     syncSourcesButton();
    }
    state.localTest = null;
   } else if (Array.isArray(packet.models)) {
    state.models[provider] = packet.models.map(m => String(m ?? '').trim()).filter(Boolean);
   }
   state.testResult[provider] = {
    ok: !!packet.ok,
    detail: String(packet.detail || (packet.ok ? '连接检查通过' : '连接检查失败'))
   };
   refreshTestSection(provider);
   if (provider === 'local' && state.tab === 'local' && !document.activeElement?.matches('input,textarea,select')) {
    // Reveal the result in a short window without moving keyboard focus.
    $(packet.ok ? 'prefLocalModel' : 'prefLocalStatusBox')?.scrollIntoView({block:'nearest'});
   }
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
    if (state.initialMode !== dispatchDefaults(nextPrefs).mode) restoreDispatchMode(true);
    state.saveFeedback = null;
    if (ui.dialog==='preferences'&&state.credentialAfterSave){
     const provider=state.credentialAfterSave;state.credentialAfterSave='';
     state.localAuto = ''; // A confirmed ID is now part of the saved settings.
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
 window.saveDispatchDefaults = saveDispatchDefaults;
 window.applyPreferences = applyPreferences;
 window.preferencesResult = preferencesResult;
 window.refreshAppUpdate = refreshAppUpdate;
})();
