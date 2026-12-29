'use strict';
(() => {
 const SOURCE_ITEMS = [
  {
   id: 'codex',
   name: 'Codex',
   sub: '',
   scope: '文件工具',
   icon: 'terminal',
   desc: '可读取项目、运行命令。接入已有会话时沿用原客户端权限。'
  },
  {
   id: 'gravity',
   name: 'Antigravity',
   sub: '沿用客户端权限',
   scope: '文件工具',
   icon: 'layers',
   desc: '使用已绑定的本机客户端协作。临时协作时自动跳过。'
  },
  {
   id: 'cage',
   name: 'Claude Cage',
   sub: 'Desktop / Code · 仅 Debian',
   scope: '文件工具',
   icon: 'hex',
   desc: 'Desktop 可收发消息，自动派工使用 Code。不接入本机 Claude。'
  },
  {
   id: 'dsh',
   name: 'DeepSeek Harness',
   sub: '官方 dsh · 发往 DeepSeek',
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
  codex: {sub:'专属或临时会话', desc: '使用工作台专属会话或临时执行。不会接管 Codex 桌面对话。'},
  gravity: {sub: '独立 CLI · agy.exe', desc: '每次独立执行，不绑定桌面会话。临时协作时自动跳过。'},
  cage: {name: 'Claude Cage', sub: '', scope: '仅限 macOS', desc: 'Windows 不支持 Claude Cage，也不会接入本机 Claude。'}
 };
 const hintLabels = {detected:'已发现命令', missing:'未发现命令', setup:'需配置', unknown:'待验证'};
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

 // A local executable is not proof of a working session. Prefer the active
 // workspace's connection state and never probe a provider from this dialog.
 function sourceInfo(source) {
  const item = onWindows() ? { ...source, ...WINDOWS_COPY[source.id] } : source;
  const {id} = item;
  const live = id==='cage' && !S.root ? null : S.providers?.[id];
  const hint = S.sourceHints?.[id];
  let label = '', detail = item.desc, status = '';
  if (available(id)) {
   if (live?.loading || typeof live?.available === 'boolean') {
    label = connectionLabel(live);
    status = live.loading ? 'unknown' : connectionReady(live) ? 'ready' : 'setup';
    if (id==='cage' && !live.loading) {
     const desktop = desktopState();
     if (connectionReady(live)) {
      label = desktop.connected ? 'Code 和 Desktop 就绪' : 'Code 就绪';
      status = 'ready';
     } else if (desktop.signed) {
      label = desktop.connected ? 'Desktop 就绪' : 'Desktop 已登录';
      status = desktop.connected ? 'ready' : 'unknown';
     } else if (!label.startsWith('Code ')) label = 'Code ' + label;
     const tasks = connectionReady(live) ? 'Code 已登录，可独立派工。' : codeState(live)==='ready' ?
      'Code 已登录，项目连接待检查。' : 'Code '+codeLabel(live)+'。仅无人值守派工需要接入 Code。';
     detail = `Desktop ${desktop.account} · ${desktop.title} · ${desktop.link}。${tasks}`;
    } else if (live.probe?.status==='failed') {
     detail='检查本地服务地址和端口，在个性化设置中点击「测试连接」。';
    } else if (!live.loading && !live.available) {
     detail = id === 'local' ? '在个性化设置中核对本机服务地址和模型 ID，再测试连接。'
      : id === 'dsh' ? '在个性化设置中核对官方 dsh、Node.js 和密钥。'
      : '打开「连接 Agent」查看原因，修复后点「重新检查」。';
    }
   } else if (typeof hint?.status === 'string' && Object.hasOwn(hintLabels, hint.status)) {
    status = hint.status;
    label = hintLabels[status];
    if (typeof hint.detail === 'string' && hint.detail.trim()) detail = hint.detail;
   }
  }
  const sub = [item.sub, label && item.scope].filter(Boolean).join(' · ');
  return `<span class="srcTitleRow">
   <span class="srcName">${escHtml(item.name)}</span>
   ${sub ? `<span class="srcSub">${escHtml(sub)}</span>` : ''}
   <span class="srcScopeTag" data-status="${status}">${escHtml(label || item.scope)}</span>
  </span>
  <span class="srcDesc">${escHtml(detail)}</span>`;
 }

 function renderRow(item) {
  const disabled = !available(item.id);
  const checked = state.selected.has(item.id);
  const row = `<label class="srcRow ${checked ? 'isSelected' : ''}" data-src-row="${item.id}" ${disabled ? 'aria-disabled="true"' : ''}>
   <input class="srcCheckInput" type="checkbox" data-source="${item.id}" ${disabled ? 'disabled' : ''} ${checked ? 'checked' : ''} aria-labelledby="source-desc-${item.id}">
   <span class="srcCheckVisual" aria-hidden="true">${iconMarkup('check', 12)}</span>
   <span class="srcBadge ${item.id}" aria-hidden="true">${iconMarkup(item.icon, 16)}</span>
   <span class="srcInfo" id="source-desc-${item.id}">${sourceInfo(item)}</span>
  </label>`;
  if (item.id !== 'cage' || disabled) return row;
  return `<div class="srcCage">${row}
   <label id="srcCageAutoRow" ${checked ? '' : 'hidden'}>
    <span class="srcDesc"><strong id="srcCageAutoTitle">自动接入 Desktop</strong>
     <span id="srcCageAutoHint">仅匹配并切换到 Cage 已共享的工作间。允许消息桥查看成员、收发消息，无需逐项目确认。不新增共享，不自动参与派工。${privateRoom() ? '临时协作中，接入已暂停' : '临时协作时暂停'}，可随时关闭。</span>
    </span>
    <span class="prefSwitch">
     <input type="checkbox" role="switch" id="srcCageAuto" class="prefSwitchInput" aria-labelledby="srcCageAutoTitle" aria-describedby="srcCageAutoHint"
      ${checked ? '' : 'disabled'} ${checked && S.preferences?.cageDesktopAuto===true ? 'checked' : ''}>
     <span class="prefSwitchTrack" aria-hidden="true"><span class="prefSwitchThumb"></span></span>
    </span>
   </label>
  </div>`;
 }

 // The packager uses Engine/roster.py. Existing teams are never rearranged.
 const starterPlans = /* starter plans */{};
 function teamSummary() {
  const options = candidates();
  if (!options.length && state.selected.size) {
   return `<div class="srcFootWarn">Antigravity 不参与临时协作。请加选其他来源，或保存后在个性化设置中关闭「临时协作」。</div>`;
  }
  const ordered = orderedSelected().filter(id=>options.some(item=>item.id===id));
  const leader = options.length ? aliases[ordered[0]] : '';
  const plan = starterPlans[ordered.join(',')];
  const tools = options.filter(item => !textSource(item.id)).map(item => aliases[item.id]);
  const roles = [['Bee1','执行',1],['Bee2','执行',4],['Reviewer1','复核',2],['Liaison1',liaisonTask(),3]];
  const members = plan ? roles.filter(([, ,index])=>plan[index]).map(([name,task,index])=>
   `<span data-starter="${name}">${name} ${task} · <b>${escHtml(aliases[plan[index]])}</b></span>`
  ).join(' ') : 'Bee1 执行 · Reviewer1 复核 · Liaison1 '+liaisonTask();
  const access = tools.length ? tools.join('、') + ' 连接后可读取项目文件。' :
   leader ? '当前团队只能处理文字。要操作文件，请加选带文件工具的来源。' :
   '选择带文件工具的来源，成员连接后才能读取项目。';
  return `<dl class="srcTeam">
   <dt>新工作间</dt><dd>${leader ? `<strong>${escHtml(leader)}</strong>（Supervisor1）分工、验收${supervised()?'，由主管统一答复':''}。` : '勾选来源后可选主控。'}派工时自动加载主控技能。</dd>
   <dt>组员</dt><dd class="srcMembers">${members}</dd>
   <dt>文件工具</dt><dd>${escHtml(access)}</dd>
   <dt>写入许可</dt><dd>在「成员设置」中选能提交文件提案的 Worker。逐级审批和主管终审通过后，工作台才写入。</dd>
  </dl>`;
 }

 function renderFeedback() {
  if (!state.error) return '';
  return `<div class="srcFeedback">
   ${iconMarkup('failed', 14)}
   <span><strong>未能保存，已保留本次选择。</strong> ${escHtml(state.error)}</span>
  </div>`;
 }

 function renderBody() {
  return `<div id="srcRoot">
   <div class="srcLead">
    ${iconMarkup('info', 14)}
    <span>${state.required ? '勾选来源并选择主控。保存后新建工作间，或打开已有文件夹。' : '取消接入仍会保留成员和历史。已有工作间不会重新组队。'}${privateRoom() ? '临时协作会跳过 Antigravity。' : ''}</span>
   </div>
   <div id="srcList" class="srcList" role="group" aria-label="可接入的 Agent 来源">
    ${SOURCE_ITEMS.map(renderRow).join('')}
   </div>
  </div>`;
 }

 function renderFooter() {
  return `<div id="srcPreview" aria-live="polite" aria-atomic="true">${teamSummary()}</div>
  <div id="srcFeedbackBox" role="alert"></div>
  <div id="srcActions">${renderActions()}</div>`;
 }

 function renderActions() {
  const count = state.selected.size;
  const cancelMarkup = state.required
   ? ''
   : (typeof cancelBtn === 'function' ? cancelBtn() : '<button type="button" class="soft" data-act="dismiss">取消</button>');
  const saveText = state.saving ? '正在保存…' : state.error ? '重试保存' : (state.required ? '保存并继续' : '保存');
  return `<div class="srcFootStatus">
   <span>已选 <b id="srcCount">${count}</b> / ${SOURCE_ITEMS.filter(item=>supportedSource(item.id)).length}</span>
   ${count === 0 ? '<span class="srcFootWarn">请至少勾选 1 项</span>' : defaultLeader()}
  </div>
  ${cancelMarkup}
  <button type="button" id="sourceSave" class="primary" data-src-act="save" ${state.error?'aria-describedby="srcFeedbackBox"':''} ${count === 0 || state.saving ? 'disabled' : ''}>${saveText}</button>`;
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
   dom('source-desc-'+item.id, sourceInfo(item));
  }
  const auto = $('srcCageAuto');
  if (auto) {
   const selected = state.selected.has('cage');
   if (!selected) auto.checked = false;
   auto.disabled = state.saving || !selected;
   $('srcCageAutoRow').hidden = !selected;
  }
  $('srcPreview').hidden=!!state.error;
  dom('srcPreview', teamSummary());
  dom('srcFeedbackBox', renderFeedback());
  dom('srcActions', renderActions());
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
  try {
   const packet = { sources: orderedSelected() };
   if (state.selected.has('cage') && $('srcCageAuto')) packet.cageDesktopAuto = $('srcCageAuto').checked;
   post('setSources', packet);
  } catch {
   sourcesResult({ok:false,detail:'暂时无法向工作台提交设置，请重试。'});
  }
 }

 function onModalChange(e) {
  const input = e.target;
  if (input?.id==='srcCageAuto' && !state.saving) {
   state.error = '';
   syncSelectionUI();
   return;
  }
  if(input?.id==='srcLeader'&&!state.saving&&state.selected.has(input.value)){
   state.lead=input.value;
   if (state.error) {
    state.error = '';
    syncSelectionUI();
    $('srcLeader')?.focus({preventScroll:true});
   } else dom('srcPreview', teamSummary());
   return;
  }
  if (!input || input.tagName !== 'INPUT' || !input.dataset.source) return;
  const id = input.dataset.source;
  if (state.saving || !available(id)) { input.checked = state.selected.has(id); return; }
  if (input.checked) state.selected.add(id);
  else state.selected.delete(id);
  state.error = '';
  syncSelectionUI();
  if (id === 'cage' && input.checked) $('srcCageAutoRow')?.scrollIntoView({block:'nearest'});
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
   } else for (const item of SOURCE_ITEMS) dom('source-desc-'+item.id, sourceInfo(item));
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
  if (!state.saving || !packet || typeof packet !== 'object') return;
  state.saving = false;

  if (!packet.ok) {
   state.prevBeforeSave = null;
   state.error = String(packet.detail || '请检查本机数据目录权限后重试。');
   syncSelectionUI();
   if ($('sourceSave')) $('sourceSave').focus({preventScroll:true});
   else if (typeof toast === 'function') toast(state.error, true);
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
