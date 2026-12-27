// Offline WebKit check with the standard Tests/Render/fixture.py snapshot.
// Use the browser's own animation clock and computed styles, not a timer loop.
const assertMotion = (test,reason) => { if (!test) throw new Error(reason); };
const html = document.documentElement;
const initialPause = html.classList.contains('motionPaused');
assertMotion(initialPause===(document.hidden||!document.hasFocus()),'window focus not reflected in motion state');
window.setMotionEnvironment({active:true,lowPower:false});
assertMotion(!html.classList.contains('motionPaused')&&!flights.paused,'native focus did not activate motion');
const styleOf = el => getComputedStyle(el);
const motionReduced = matchMedia('(prefers-reduced-motion:reduce)').matches;
const sleeping = [...document.querySelectorAll('#cast .station.sleep')];
assertMotion(sleeping.length >= 3,'requires three sleeping canvas members');
const [node,worker] = sleeping;
const face = node.querySelector('.face');
const artNode = node.querySelector('.sprite > .bee');
const z = node.querySelector('.zzz');
const down = artNode.querySelector('.down');
const awake = artNode.querySelector('.awake');
const openEyes = () => styleOf(awake).display !== 'none' && styleOf(down).display === 'none';
const geometry = () => {
  const box=node.querySelector('.plate').getBoundingClientRect();
  return [box.x,box.y,box.width,box.height,node.style.transform].join(',');
};
const still = geometry();
assertMotion(awake && z && !openEyes(),'initial sleeping pose');
const delays=sleeping.map(x=>styleOf(x).getPropertyValue('--beeDelay').trim());
assertMotion(new Set(delays).size > 1 && delays.every(d=>parseFloat(d)<=0),'missing stagger');
if(!motionReduced){
  assertMotion(styleOf(artNode).animationName==='hiveBreath' && styleOf(z).animationName==='hiveDream','missing idle motion');
  assertMotion(new Set(sleeping.map(x=>styleOf(x.querySelector('.bee')).animationDelay)).size > 1,'unapplied stagger');
  const breath=artNode.getAnimations()[0], dream=z.getAnimations()[0];
  const endless=()=>document.getAnimations().filter(a=>a.effect.getTiming().iterations===Infinity);
  assertMotion(!endless().length&&[breath,dream].every(a=>a.effect.getTiming().iterations===2),'unbounded idle animation');
  function seek(a,t){
    const {duration,delay}=a.effect.getTiming();
    // Use the following cycle so a negative stagger never seeks before start.
    a.currentTime=duration*(1+t)+delay;
  }
  seek(breath,0); seek(dream,0);
  const start=styleOf(artNode).transform, marks=styleOf(z).transform;
  seek(breath,.49); seek(dream,.77);
  assertMotion(styleOf(artNode).transform!==start && styleOf(z).transform!==marks,'stationary artwork');
  assertMotion(still===geometry(),'motion moved the label or drag target');
}
face.focus({preventScroll:true,focusVisible:true});
const keyboard = face.matches(':focus-visible');
if(keyboard)assertMotion(openEyes(),'keyboard focus did not wake the character');
face.blur();
const next = structuredClone(S);
next.bees.find(b=>b.id===worker.dataset.node).status = 'running';
window.receive({...next,type:'state'});
const fly=worker.querySelector('.bee.flying');
const wings=[fly.querySelector('.down'),fly.querySelector('.up')];
const animated=[artNode,z,fly,...wings];
if(motionReduced){
  assertMotion(animated.every(e=>styleOf(e).animationName==='none'),'reduced motion still animating');
  assertMotion(styleOf(wings[1]).display==='none','overlapping wings');
}else{
  const gap=Math.abs(parseFloat(styleOf(wings[0]).animationDelay)-parseFloat(styleOf(wings[1]).animationDelay));
  assertMotion(Math.abs(gap-.09)<.00001,'wing poses out of phase');
}
for(let cycle=0;cycle<3;cycle++){
  $('view').classList.add('dragging');node.classList.add('moving');
  assertMotion(openEyes() && styleOf(z).visibility==='hidden','grabbed pose');
  assertMotion(animated.every(e=>styleOf(e).animationPlayState==='paused'),'drag did not freeze animation');
  $('view').classList.remove('dragging');node.classList.remove('moving');
  html.classList.add('motionPaused');
  assertMotion(!openEyes() && animated.every(e=>styleOf(e).animationPlayState==='paused'),'background animation');
  html.classList.remove('motionPaused');
  if(!motionReduced)assertMotion(animated.every(e=>styleOf(e).animationPlayState==='running'),'motion failed to resume');
}
const dense=$('graph').classList.contains('dense');
const extras=Array.from({length:18},()=>node.cloneNode(true));
$('graph').classList.add('dense');$('cast').append(...extras);
const last=extras.at(-1);
assertMotion(styleOf(last.querySelector('.bee')).animationName==='none' &&
             styleOf(last.querySelector('.zzz')).animationName==='none','too many idle animations');
last.classList.add('chosen');
if(!motionReduced)assertMotion(styleOf(fly).animationName==='bob' &&
                              styleOf(last.querySelector('.bee')).animationName==='hiveBreath','overview lost active motion');
extras.forEach(el=>el.remove());
$('graph').classList.toggle('dense',dense);
// Live operations stay in the log; inactive windows should not create or replay
// their effects. A user-triggered sequence pauses in place instead.
const entry=id=>({id,actor:worker.dataset.node,source:worker.dataset.node,target:'folder',
 kind:'write',phase:'done',path:'example.txt',sender:'Bee1',receiver:'folder',at:Date.now()});
const update=()=>window.receive(structuredClone(next));
next.transfers=[entry('outgoing')];update();
assertMotion(flights.active.size===1&&!!flights.frame===!motionReduced,'foreground flight clock');
window.setMotionEnvironment({active:false,lowPower:false});
assertMotion(!flights.active.size&&!flights.frame&&flights.paused,'background flight still running');
next.transfers.push(entry('background'));update();
assertMotion(!flights.active.size&&!flights.frame&&S.transfers.length===2,'lost or animated a background delivery');
window.setMotionEnvironment({active:true,lowPower:true});
update();
assertMotion(!flights.active.size,'stale animation after uncover');
next.transfers.push(entry('economy'));update();
const economy=flights.active.get('economy');
assertMotion(html.classList.contains('lowPower')&&flights.still&&!flights.frame&&economy.expiry&&
             economy.event.path==='example.txt'&&economy.el.querySelector('svg')&&!economy.el.textContent.trim()&&
             economy.el.style.opacity==='1','missing economy cue');
const endlessCount=()=>document.getAnimations().filter(a=>a.effect.getTiming().iterations===Infinity).length;
assertMotion(!endlessCount(),'continuous animation in low power mode');
window.setMotionEnvironment({active:true,lowPower:false});
assertMotion(!!flights.frame===!motionReduced&&!!economy.expiry===motionReduced,'power source change lost active flight');
playSequence('path','example.txt');
const replay=flights.replay;
assertMotion(replay.timer&&replay.index===0,'missing playback timer');
window.setMotionEnvironment({active:false,lowPower:false});
assertMotion(!flights.frame&&!replay.timer&&![...flights.active.values()].some(f=>f.expiry),'playback still waking inactive window');
window.setMotionEnvironment({active:false,lowPower:true});
window.setMotionEnvironment({active:true,lowPower:true});
assertMotion(replay.timer&&replay.index===0&&!flights.frame&&flights.active.size===1,'playback did not resume in place');
stopPlayback();
window.setMotionEnvironment({active:true,lowPower:false});
next.bees.find(b=>b.id===worker.dataset.node).status='done';
update();
assertMotion(!endlessCount()&&!flights.frame&&!flights.active.size,'continuous work after all bees returned to sleep');
// Finish bounded CSS effects using WebKit's own clock. No sleeps or monitoring.
for(const a of document.getAnimations())a.finish();
assertMotion(!document.getAnimations().some(a=>a.playState==='running'),'idle animation clock survived settlement');
window.setMotionEnvironment({active:!initialPause,lowPower:false});
return {motionReduced,keyboard,sleeping:sleeping.length,cycles:3,power:true,hidden:true,replay:true};

