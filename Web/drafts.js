'use strict';
// The open draft belongs to the textarea. Only parked chat drafts live here,
// never a whole state packet, provider form, confirmation or sent-message log.
const drafts=(()=>{
 const parked=new Map(),limit=24;
 const box=$('prompt');
 let ticket=null,sequence=0;
 const absolute=root=>/^(?:\/|[a-z]:[\\/]|\\\\[^\\]+\\[^\\]+)/i.test(root);
 const endpoint=b=>b?JSON.stringify([b.id,b.provider,b.client,!!b.attached,b.attached?b.session:'']):'';
 const owner=target=>target==='flow'?(conversation.mode==='auto'?currentLead():supervisor()):find(target);
 const key=(target,privacy=privateRoom())=>JSON.stringify([S.root,privacy,target,endpoint(owner(target))]);
 const permitted=(b,state=S)=>!!b&&b.role!=='router'&&!b.sourceDisabled&&
  (state.preferences?.supervisorOnly===false||b.role==='king')&&
  !(state.preferences?.privateMode&&(b.attached||['peer','gravity'].includes(b.provider)));
 function park(leaving=false){
  const target=ui.target,recipient=owner(target);
  if(box.value&&box.value.length<=box.maxLength&&absolute(S.root)&&(recipient||target==='flow')){
   const id=key(target);
   parked.delete(id);
   parked.set(id,{root:S.root,target,privacy:privateRoom(),recipient:recipient?.id,endpoint:endpoint(recipient),
    mode:conversation.mode,leader:conversation.leader,follow:target==='flow'?conversation.follow:'',leaving,ticket,
    value:box.value,start:box.selectionStart,end:box.selectionEnd,direction:box.selectionDirection});
   if(parked.size>limit)parked.delete(parked.keys().next().value);
  }
  box.value='';ticket=null;
 }
 function take(target){
  const id=key(target),entry=parked.get(id);
  if(!entry||entry.recipient&&!permitted(find(entry.recipient)))return;
  parked.delete(id);
  box.value=entry.value;ticket=entry.ticket;
  box.setSelectionRange(entry.start,entry.end,entry.direction);
  toast(ticket?'已恢复草稿，正在等待发送回执。':'已恢复未发送的草稿，请核对收件人。');
  return true;
 }
 // Save against the old packet before replacing S. A newly restricted direct
 // recipient must never address their message to the main conversation.
 function prepare(next){
  if(S.root!==next.root){park(true);return 'room'}
  const target=ui.target,prior=owner(target),person=next.bees.find(b=>b.id===(target==='flow'?prior?.id:target));
  const privateNext=next.preferences?.privateMode===true,filled=!!box.value;
  if(target!=='flow'&&!permitted(person,next)){
   park();ui.target='flow';
   if(next.preferences?.supervisorOnly===false)ui.selected='';
   return filled?'restricted':'recipient';
  }
  if(prior&&(endpoint(person)!==endpoint(prior)||target==='flow'&&prior.role==='worker'&&
    (!person.enabled||person.role!=='worker'||!permitted(person,next)))){
   park();return filled?'restricted':'recipient';
  }
  // A visible goal can move into stricter temporary collaboration. Never bring
  // a private draft out, or replace another draft already in that scope.
  if(privateNext!==privateRoom()&&(!privateNext||target!=='flow'||parked.has(key(target,true)))){
   park();return filled?'privacy':'recipient';
  }
 }
 function resume(change){
  let last,main,removed=false;
  for(const [id,entry] of parked){
   if(entry.root!==S.root)continue;
   if(entry.recipient&&entry.endpoint!==endpoint(find(entry.recipient))){
    parked.delete(id);removed=true;continue;
   }
   if(change!=='room')continue;
   if(entry.ticket)ui.progress=entry.ticket.token;
   if(entry.privacy!==privateRoom())continue;
   if(entry.leaving)last=entry;
   if(entry.target==='flow')main=entry;
   entry.leaving=false;
  }
  if(change==='room'){
   const restore=last||main;
   if(restore){
    conversation.mode=restore.mode;
    conversation.leader=canLead(find(restore.leader))?restore.leader:'';
    if(main&&S.runs.some(r=>r.id===main.follow)&&main.endpoint===endpoint(owner('flow')))conversation.follow=main.follow;
    if(restore.target!=='flow'&&permitted(find(restore.target)))ui.selected=ui.target=restore.target;
   }
  }
  if(change&&take(ui.target))return;
  if(removed)toast('收件人已移除或更换，已清除对应草稿。',true);
  else if(change==='restricted'||change==='room'&&last)toast('收件人当前不可用，草稿已留在原对话。');
  else if(change==='privacy')toast('已切换协作模式，草稿留在原模式中。');
 }
 // A receipt refers to one revision, even if another room contains identical
 // text. Editing detaches the revision without retaining an extra input copy.
 function begin(follow){
  ui.progress=Date.now()+'-'+(++sequence);
  ticket={token:ui.progress,follow};
 }
 function finish(packet,accepted){
  const token=packet.token;
  if(!token)return false;
  const local=token===ui.progress&&(packet.root===undefined||packet.root===S.root);
  let completed;
  if(local&&ticket?.token===token){
   completed=ticket;ticket=null;
   if(accepted)box.value='';
  }
  for(const [id,entry] of parked){
   if(entry.ticket?.token!==token||packet.root!==undefined&&packet.root!==entry.root)continue;
   completed=entry.ticket;
   if(accepted)parked.delete(id);else entry.ticket=null;
   break;
  }
  if(local){
   if(accepted&&completed?.follow&&completed.follow===conversation.follow)conversation.follow='';
   ui.progress='';
  }
  return local;
 }
 box.addEventListener('input',()=>{ticket=null});
 return {prepare,resume,park,take,begin,finish,permitted,
  address:()=>JSON.stringify([key(ui.target),supervised(),conversation.mode,conversation.follow,
   ui.target==='flow'&&S.bees.filter(b=>b.enabled).map(b=>[endpoint(b),b.role,!!b.sourceDisabled,!!b.write])]),
  get:target=>parked.get(key(target))?.value};
})();
