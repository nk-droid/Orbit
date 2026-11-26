import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const server = await createServer({ configFile:false, server:{middlewareMode:true,hmr:false,ws:false}, optimizeDeps:{noDiscovery:true,include:[]}, logLevel:'error' })
const tick = () => new Promise(resolve => setTimeout(resolve, 10))
const deferred = () => { let resolve; const promise = new Promise(r => { resolve=r }); return { promise, resolve } }
const fixture = JSON.parse(await readFile('../../shared/fixtures/screen-consent.json'))
let screen
try {
 const { screenRequest, validConsent, screenIntent } = await server.ssrLoadModule('/src/lib/screen-policy.ts')
 const { ScreenAwareness } = await server.ssrLoadModule('/src/lib/screen-awareness.ts')
 for(const args of fixture.valid) screenRequest(args)
 for(const row of fixture.intents) assert.equal(screenIntent(row.text),row.intent,'intent: '+row.text)
 assert.throws(()=>screenRequest({action:'snapshot',question:'\u200b\u3164 '}))
 assert.equal(screenIntent('Look at my screen\nwhat is on it'),'snapshot')
 for(const args of fixture.invalid) assert.throws(()=>screenRequest(args))
 for(const row of fixture.consents) assert.equal(validConsent({id:'current',owner:'user-a',expiresAt:60000},row.id,row.owner,row.now),row.valid)
 let captures=0, reads=0, cloudStops=0, tracksStopped=0, inference=deferred()
 const vision={load:async()=>{},infer:async()=>inference.promise,close:()=>{}}
 const makeStream=()=>{
  const listeners=new Map(), track={readyState:'live',stop(){this.readyState='ended';tracksStopped++},addEventListener(name,fn){listeners.set(name,fn)}}
  return {getTracks:()=>[track],getVideoTracks:()=>[track],revoke:()=>listeners.get('ended')?.()}
 }
 let current=makeStream()
 screen=new ScreenAwareness('user-a',async()=>{cloudStops++},vision,async()=>{captures++;return current},async()=>{reads++;return {pixels:new ArrayBuffer(16),width:2,height:2}})
 const requested=screen.request({action:'snapshot'})
 assert.equal(requested.status,'confirmation_required'); assert.equal(captures,0); assert.equal(reads,0)
 assert.equal(screen.request({action:'confirm',approved:true}).status,'error');assert.equal(captures,0)
 await screen.approve('wrong-id');assert.equal(captures,0)
 await screen.approve(requested.requestId);assert.equal(captures,0,'Missing local model cannot open capture')
 await screen.loadModel()
 const pending=screen.approve(requested.requestId);await tick()
 assert.equal(cloudStops,1);assert.equal(captures,1);assert.equal(reads,1);assert.equal(tracksStopped,0,'One-shot analysis keeps the source for later requests in this session')
 inference.resolve('PRIVATE LOCAL ANSWER');await pending
 assert.equal(screen.snapshot().phase,'result');assert.equal(screen.snapshot().answer,'PRIVATE LOCAL ANSWER')
 assert.ok(!JSON.stringify(screen.request({action:'status'})).includes('PRIVATE'),'Cloud tools cannot read local answers')
 screen.finish();assert.equal(screen.snapshot().phase,'idle');assert.equal(screen.snapshot().approved,true);assert.equal(screen.snapshot().answer,'');assert.equal(tracksStopped,0)
 const realClock=Date.now;Date.now=()=>realClock()+3_600_000
 const again=screen.request({action:'snapshot',question:'PRIVATE FOLLOWUP QUESTION'});await tick();Date.now=realClock
 assert.equal(again.status,'local_processing');assert.equal(screen.snapshot().pending,null);assert.equal(captures,1);assert.equal(reads,2);assert.equal(cloudStops,2)
 assert.equal(screen.snapshot().phase,'result');assert.ok(!JSON.stringify(again).includes('PRIVATE FOLLOWUP'))
 const fresh=new ScreenAwareness('user-b',async()=>{},vision,async()=>{throw Error('Unapproved')},async()=>{throw Error('No frame')})
 assert.equal(fresh.snapshot().approved,false);assert.equal(fresh.request({action:'snapshot'}).status,'confirmation_required');fresh.dispose()
 current.revoke();assert.equal(screen.snapshot().approved,true);assert.equal(screen.snapshot().sourceReady,false)
 const reconnect=screen.request({action:'snapshot'});assert.equal(reconnect.status,'source_selection_required');assert.equal(screen.snapshot().pending,null);assert.equal(captures,1)
 current=makeStream();await screen.chooseSource();assert.equal(captures,2);assert.equal(reads,3)
 screen.stop();assert.equal(screen.snapshot().answer,'');assert.equal(screen.snapshot().phase,'idle');assert.equal(screen.snapshot().approved,false)
 const old=screen.request({action:'snapshot'}), replacement=screen.request({action:'stream'})
 await screen.loadModel();await screen.approve(old.requestId);assert.equal(captures,2,'Replaced first confirmation cannot grant session access')
 const realNow=Date.now;Date.now=()=>screen.snapshot().pending.expiresAt+1
 await screen.approve(replacement.requestId);Date.now=realNow;assert.equal(captures,2,'Expired first confirmation cannot grant session access')
 screen.stop()
 // A late OS picker result must be stopped without reading any frame.
 const choosing=deferred();let lateReads=0
 screen=new ScreenAwareness('user-a',async()=>{},vision,()=>choosing.promise,async()=>{lateReads++;return {pixels:new ArrayBuffer(16),width:2,height:2}})
 const late=screen.request({action:'snapshot'});await screen.loadModel();const approving=screen.approve(late.requestId)
 screen.dispose();const abandoned=makeStream();choosing.resolve(abandoned);await approving;assert.equal(lateReads,0);assert.equal(abandoned.getTracks()[0].readyState,'ended')
 // A late local answer after Stop cannot reappear or become a cloud result.
 inference=deferred();current=makeStream()
 screen=new ScreenAwareness('user-a',async()=>{},vision,async()=>current,async()=>({pixels:new ArrayBuffer(16),width:2,height:2}))
 const stopped=screen.request({action:'snapshot'});await screen.loadModel();const running=screen.approve(stopped.requestId);await tick();screen.stop();inference.resolve('LATE PRIVATE ANSWER');await running
 assert.equal(screen.snapshot().answer,'');assert.equal(screen.snapshot().phase,'idle')
 // The browser may return a source before the cloud session finishes closing.
 // Pixels must remain unread until shutdown completes, even for a fast picker.
 const closing=deferred();let guardedReads=0
 current=makeStream();inference=deferred()
 screen=new ScreenAwareness('user-a',()=>closing.promise,vision,async()=>current,async()=>{guardedReads++;return {pixels:new ArrayBuffer(16),width:2,height:2}})
 const guarded=screen.request({action:'snapshot'});await screen.loadModel();const waitingForCloud=screen.approve(guarded.requestId);await tick()
 assert.equal(guardedReads,0,'Local pixels cannot be read while cloud shutdown is pending')
 closing.resolve();await tick();assert.equal(guardedReads,1)
 inference.resolve('Local fixture');await waitingForCloud;screen.stop()
 // Stream revocation clears local text and rejects an in-flight late answer.
 current=makeStream();inference=deferred()
 screen=new ScreenAwareness('user-a',async()=>{},vision,async()=>current,async()=>({pixels:new ArrayBuffer(16),width:2,height:2}))
 const streaming=screen.request({action:'stream'});await screen.loadModel();const watch=screen.approve(streaming.requestId);await tick()
 current.revoke();inference.resolve('REVOKED PRIVATE ANSWER');await watch
 assert.equal(screen.snapshot().phase,'idle');assert.equal(screen.snapshot().answer,'')
 // Chrome's first download can take minutes. Refresh the pending card after the
 // user's preparation action, without granting consent or opening capture.
 screen.dispose()
 const download=deferred();let downloadCaptures=0
 screen=new ScreenAwareness('user-a',async()=>{}, {...vision,load:()=>download.promise},async()=>{downloadCaptures++;throw Error('No capture during setup')},async()=>({pixels:new ArrayBuffer(16),width:2,height:2}))
 screen.request({action:'snapshot'});const preparing=screen.loadModel()
 const clock=Date.now
 try {
  Date.now=()=>clock()+120_000;download.resolve();await preparing
  assert.ok(screen.snapshot().pending.expiresAt>Date.now())
  assert.equal(screen.snapshot().approved,false);assert.equal(downloadCaptures,0)
 } finally {Date.now=clock}
 // Spoken and typed confirmations: a yes grants the same session approval as the button, but never opens the OS picker.
 {
  const { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
  screen.dispose()
  let picked=0
  const open=()=>{ const next=new ScreenAwareness('user-a',async()=>{},vision,async()=>{picked++;return current},async()=>({pixels:new ArrayBuffer(16),width:2,height:2})); const group=new ApprovalGroup({screen:next.groupActions}); next.group=group; return {next,group} }
  let {next,group}=open()
  const asked=next.request({action:'snapshot',question:'What is open?'})
  assert.equal(asked.approvalPrompt,'Can Orbit look at your screen on this device for this session? Say yes or no.'); assert.match(asked.message,/Ask the user the approvalPrompt/)
  assert.deepEqual(group.members().map(member=>[member.source,member.id,member.voice]),[['screen',asked.requestId,true]])
  assert.equal(await group.hear('yes','voice'),'yes');assert.equal(group.view().entries[0].state,'failed','without the local model there is nothing to approve yet')
  assert.equal(next.snapshot().approved,false)
  next.dispose();({next,group}=open())
  const again=next.request({action:'snapshot',question:'What is open?'});await next.loadModel()
  assert.equal(await group.hear('yes please','typed'),'yes')
  assert.equal(next.snapshot().approved,true);assert.equal(next.snapshot().pending,null);assert.equal(next.snapshot().phase,'reconnect');assert.equal(picked,0,'the OS picker still needs a tap');assert.equal(group.view().entries[0].state,'approved');assert.ok(again.requestId)
  next.dispose();({next,group}=open())
  next.request({action:'snapshot',question:'What is open?'});await next.loadModel()
  assert.equal(await group.hear('no','voice'),'no');assert.equal(next.snapshot().approved,false);assert.equal(next.snapshot().phase,'idle');assert.equal(picked,0)
  next.dispose()
 }
 // Answers are read aloud only with voices the browser marks as local; remote voices would send the text to a server.
 {
  const { LocalSpeaker } = await server.ssrLoadModule('/src/lib/local-speaker.ts')
  globalThis.SpeechSynthesisUtterance ??= class { constructor(text) { this.text = text } }
  const spoken = [], synth = (voices) => ({ speaking: false, getVoices: () => voices, speak: u => spoken.push([u.text, u.voice.name]), cancel: () => spoken.push(['cancel']) })
  const remote = { name: 'Google US English', lang: 'en-US', localService: false }, local = { name: 'Samantha', lang: 'en-US', localService: true }
  const onlyRemote = new LocalSpeaker(synth([remote]))
  assert.equal(onlyRemote.say('Two tabs are open.'), false); assert.deepEqual(spoken, [], 'a remote voice is never used')
  const speaker = new LocalSpeaker(synth([remote, local]))
  assert.equal(speaker.say('Two tabs are open.'), true); assert.equal(speaker.say('Two tabs are open.'), true)
  assert.deepEqual(spoken, [['Two tabs are open.', 'Samantha']], 'the local voice reads it once; an unchanged Watch answer is not repeated')
  speaker.stop(); speaker.say('Two tabs are open.')
  assert.deepEqual(spoken.slice(-2), [['cancel'], ['Two tabs are open.', 'Samantha']], 'Done stops speech and a later answer is read again')
 }
 console.log('Screen privacy checks passed: no capture before user confirmation/model readiness, expiry/owner/ID checks, long-download setup without approval, one-time approval per initialization, repeated source reuse, Done versus Stop, private tool results, and late picker/inference cancellation; answers are read aloud only with on-device voices.')
} finally {screen?.dispose();await server.close()}
