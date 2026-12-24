'use strict';
(() => {
 const SOURCE_ITEMS = [
  {
   id: 'codex',
   name: 'Codex',
   sub: '',
   scope: '项目工具',
   icon: 'terminal',
   desc: '使用 Codex 读写项目、运行命令，也可加入已有会话。'
  },
  {
   id: 'gravity',
   name: 'Antigravity',
   sub: '',
   scope: '保留会话',
   icon: 'layers',
   desc: '使用已绑定的本机客户端协作。临时协作时自动跳过。'
  },
  {
   id: 'cage',
   name: 'Claude Code',
   sub: 'Claude Cage',
   scope: '仅 Debian',
   icon: 'hex',
   desc: '只连接 Cage 里的 Claude Code，不接入本机 Claude。'
  },
  {
   id: 'dsh',
   name: 'DeepSeek Harness',
   sub: '官方 dsh',
   scope: '文字推理',
   icon: 'bolt',
   desc: '通过官方 dsh 向 DeepSeek 发送任务文字，保存后可设置密钥。'
  },
  {
   id: 'local',
   name: '本地模型',
   sub: 'Ollama / LM Studio / llama.cpp',
   scope: '文字推理',
   icon: 'grid',
   desc: '连接本机兼容接口，在设置里选择或填写模型 ID。'
  }
 ];

 const WINDOWS_COPY = {
  codex: {desc: '使用工作台专属会话或临时执行。不会接管 Codex 桌面对话。'},
  gravity: {sub: '官方 agy.exe', scope: '独立 CLI', desc: '每次独立执行，不绑定桌面会话。临时协作时自动跳过。'},
  cage: {name: 'Claude Cage', sub: '', scope: '仅限 macOS', desc: 'Windows 不支持 Claude Cage，也不会接入本机 Claude。'}
 };
 const validIds = new Set(SOURCE_ITEMS.map(item => item.id));
 const available = id => supportedSource(id) && validIds.has(id);

 const state = {
  required: false,
  selected: new Set(),
  saving: false,
  error: '',
  prevBeforeSave: null
 };

 function escHtml(value) {
  return typeof h === 'function'
   ? h(value)
   : String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
 }

 function iconMarkup(name, size = 16) {
  return typeof ico === 'function' ? ico(name, size) : '';
 }

 function readSavedSources(prefs) {
  const list = prefs && Array.isArray(prefs.sources) ? prefs.sources : [];
  return list.filter(available);
 }

 function candidates(){
  return SOURCE_ITEMS.filter(item=>state.selected.has(item.id)&&!(privateRoom()&&item.id==='gravity'));
 }
 function orderedSelected() {
  const ids=SOURCE_ITEMS.map(item=>item.id).filter(id=>state.selected.has(id));
  const options=candidates();
  const first=options.find(item=>item.id===state.lead)||options[0];
  return first?[first.id,...ids.filter(id=>id!==first.id)]:ids;
 }
 function defaultLeader(){
  const options=candidates();
  if(!options.length)return state.selected.size?'<span class="srcFootWarn">临时协作下不可派工</span>':'';
  const selected=orderedSelected()[0];
  return `<label class="srcLeader">新工作间主控<select id="srcLeader" ${state.saving?'disabled':''} title="只影响新工作间，已有主管可在主对话的皇冠菜单更换">
   ${options.map(it=>opt(it.id,it.id==='cage'?'Claude Cage':it.name,selected)).join('')}
  </select></label>`;
 }

 function renderRow(source) {
  const item = onWindows() ? { ...source, ...WINDOWS_COPY[source.id] } : source;
  const disabled = !available(item.id);
  const checked = state.selected.has(item.id);
  return `<label class="srcRow ${checked ? 'isSelected' : ''}" data-src-row="${item.id}" ${disabled ? 'aria-disabled="true"' : ''}>
   <input class="srcCheckInput" type="checkbox" data-source="${item.id}" ${disabled ? 'disabled' : ''} ${checked ? 'checked' : ''} aria-label="${escHtml(item.name)}" aria-describedby="source-desc-${item.id}">
   <span class="srcCheckVisual" aria-hidden="true">${iconMarkup('check', 12)}</span>
   <span class="srcBadge ${item.id}" aria-hidden="true">${iconMarkup(item.icon, 16)}</span>
   <span class="srcInfo">
    <span class="srcTitleRow">
     <span class="srcName">${escHtml(item.name)}</span>
     ${item.sub ? `<span class="srcSub">${escHtml(item.sub)}</span>` : ''}
     <span class="srcScopeTag">${escHtml(item.scope)}</span>
    </span>
    <span class="srcDesc" id="source-desc-${item.id}">${escHtml(item.desc)}</span>
   </span>
  </label>`;
 }

 function renderFeedback() {
  if (!state.error) return '';
  return `<div class="srcFeedback" role="alert" aria-live="assertive">
   ${iconMarkup('failed', 14)}
   <span>${escHtml(state.error)}</span>
  </div>`;
 }

 function renderBody() {
  return `<div id="srcRoot">
   <div class="srcLead">
    ${iconMarkup('info', 14)}
    <span>只连接你选中的 Agent。取消勾选会保留成员和历史，之后可在设置里重新接入。</span>
   </div>
   <div id="srcList" class="srcList" role="group" aria-label="可接入的 Agent 来源">
    ${SOURCE_ITEMS.map(renderRow).join('')}
   </div>
   <div id="srcFeedbackBox">${renderFeedback()}</div>
  </div>`;
 }

 function renderFooter() {
  const count = state.selected.size;
  const cancelMarkup = state.required
   ? ''
   : (typeof cancelBtn === 'function' ? cancelBtn() : '<button type="button" class="soft" data-act="dismiss">取消</button>');
  const saveText = state.saving ? '正在保存…' : (state.required ? '保存并继续' : '保存');
  return `<div class="srcFootStatus" aria-live="polite">
   <span>已选 <b id="srcCount">${count}</b> / ${SOURCE_ITEMS.filter(item=>supportedSource(item.id)).length}</span>
   ${count === 0 ? '<span class="srcFootWarn">请至少勾选 1 项</span>' : defaultLeader()}
  </div>
  ${cancelMarkup}
  <button type="button" id="sourceSave" class="primary" data-src-act="save" ${count === 0 || state.saving ? 'disabled' : ''}>${saveText}</button>`;
 }

 function syncSelectionUI() {
  const root = $('srcRoot');
  if (!root) return;
  for (const item of SOURCE_ITEMS) {
   const row = root.querySelector(`[data-src-row="${item.id}"]`);
   if (!row) continue;
   const checked = state.selected.has(item.id);
   row.classList.toggle('isSelected', checked);
   row.querySelector('input').disabled=state.saving||!available(item.id);
  }
  const foot = document.querySelector('#overlay .modal.srcModal .modalFoot');
  if (foot) foot.innerHTML = renderFooter();
  const feedback = $('srcFeedbackBox');
  if (feedback) feedback.innerHTML = renderFeedback();
 }

 function snapshotPreferences(prefs) {
  const src = prefs && typeof prefs === 'object' ? prefs : {};
  return {
   sources: readSavedSources(src),
   local: src.local && typeof src.local === 'object' ? { ...src.local } : { enabled: false },
   dsh: src.dsh && typeof src.dsh === 'object' ? { ...src.dsh } : { enabled: false }
  };
 }

 function handleSave() {
  if (state.saving || state.selected.size === 0) return;
  state.saving = true;
  state.error = '';
  state.prevBeforeSave = snapshotPreferences(typeof S === 'object' ? S?.preferences : null);
  syncSelectionUI();
  post('setSources', { sources: orderedSelected() });
 }

 function onModalChange(e) {
  const input = e.target;
  if(input?.id==='srcLeader'&&state.selected.has(input.value)){
   state.lead=input.value;
   return;
  }
  if (!input || input.tagName !== 'INPUT' || !input.dataset.source) return;
  const id = input.dataset.source;
  if (state.saving || !available(id)) { input.checked = state.selected.has(id); return; }
  if (input.checked) state.selected.add(id);
  else state.selected.delete(id);
  if (state.selected.size > 0 && state.error) state.error = '';
  syncSelectionUI();
 }

 function onModalClick(e) {
  const saveEl = e.target.closest('[data-src-act="save"]');
  if (saveEl) {
   handleSave();
  }
 }

 function onModalKeydown(e) {
  if (!e.isComposing && e.key === 'Enter' && commandKey(e)) {
   e.preventDefault();
   handleSave();
  }
 }

 function bindModalEvents(modalNode) {
  modalNode.addEventListener('change', onModalChange);
  modalNode.addEventListener('click', onModalClick);
  modalNode.addEventListener('keydown', onModalKeydown);
 }

 function openSources(required = false) {
  const isRequired = Boolean(required);
  if (typeof ui === 'object' && ui.dialog === 'sources' && $('srcRoot')) {
   if (isRequired && !state.required) {
    state.required = true;
    syncSelectionUI();
   }
   return;
  }

  state.required = isRequired;
  state.saving = false;
  state.error = '';
  state.prevBeforeSave = null;
  state.selected = new Set(readSavedSources(typeof S === 'object' ? S?.preferences : null));
  state.lead=[...state.selected][0]||'';

  modal('sources', '选择接入的 Agent', renderBody(), renderFooter());
  const modalNode = $('overlay')?.querySelector('.modal');
  if (modalNode) {
   modalNode.classList.add('srcModal');
   if(isRequired)modalNode.querySelector('.modalHead [data-act="dismiss"]')?.remove();
   bindModalEvents(modalNode);
   modalNode.querySelector('input[data-source]')?.focus({ preventScroll: true });
  }
 }

 function sourcesResult(packet) {
  if (!packet || typeof packet !== 'object') return;
  state.saving = false;

  if (!packet.ok) {
   state.prevBeforeSave = null;
   state.error = String(packet.detail || '保存接入来源失败，请重试。');
   syncSelectionUI();
   if (typeof toast === 'function') toast(state.error, true);
   return;
  }

  const prev = state.prevBeforeSave || snapshotPreferences(typeof S === 'object' ? S?.preferences : null);
  state.prevBeforeSave = null;
  state.error = '';

  if (typeof S === 'object' && S !== null && packet.preferences && typeof packet.preferences === 'object') {
   S.preferences = packet.preferences;
  }
  if (typeof applyPreferences === 'function' && typeof S === 'object' && S?.preferences) {
   applyPreferences(S.preferences);
  }

  const nextPrefs = typeof S === 'object' ? S?.preferences : packet.preferences;
  const nextSources = readSavedSources(nextPrefs);
  const wasLocal = prev.sources.includes('local') || !!prev.local?.enabled;
  const wasDsh = prev.sources.includes('dsh') || !!prev.dsh?.enabled;
  const nowLocal = nextSources.includes('local') || !!nextPrefs?.local?.enabled;
  const nowDsh = nextSources.includes('dsh') || !!nextPrefs?.dsh?.enabled;
  const addedLocal = !wasLocal && nowLocal;
  const addedDsh = !wasDsh && nowDsh;

  if (typeof ui === 'object' && ui.dialog === 'sources') {
   dismiss();
  }
  if (typeof toast === 'function') {
   toast(packet.detail || '已更新接入的 Agent');
  }

  if (addedLocal && typeof openPreferences === 'function') {
   openPreferences('local');
  } else if (addedDsh && !addedLocal && typeof openPreferences === 'function') {
   openPreferences('dsh');
  }
 }

 window.openSources = openSources;
 window.sourcesResult = sourcesResult;
})();
