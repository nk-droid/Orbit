// Exercise the real controller with isolated audio/network adapters. No devices,
// accounts, or cloud APIs are touched by this check.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const wait = () => new Promise(resolve => setTimeout(resolve, 120))
const sessions = [], outputs = []
let deferConnect, denied = false
class FakeAudio {
 playing = false
 captures = 0
 closed = false
 constructor(failed) { this.failed = failed; outputs.push(this) }
 async prepare() {}
 play() { this.playing = true }
 interrupt() { this.playing = false }
 async enableMic() { this.captures++; if (denied) throw new DOMException('denied', 'NotAllowedError'); return true }
 disableMic() {}
 async close() { this.closed = true; this.playing = false }
}
class FakeSession {
 isClosed = false
 sent = []
 queue = []
 wake = null
 constructor() { sessions.push(this) }
 push(message) { this.queue.push(message); this.wake?.(); this.wake = null }
 async *receive() { while (!this.isClosed) { if (!this.queue.length) await new Promise(resolve => { this.wake = resolve }); while(this.queue.length) yield this.queue.shift() } }
 async send(text, complete) { this.sent.push({ text, complete }); (this.events ??= []).push('send') }
 async sendAudioRealtime() {}
 async sendFunctionResponses(responses) { this.results = responses; (this.events ??= []).push('responses') }
 async close() { this.isClosed = true; this.wake?.() }
}
globalThis.orbitTestAudio = FakeAudio
globalThis.orbitTestAuth = { currentUser: { emailVerified:true, getIdToken:async()=> 'isolated-token' } }
globalThis.orbitTestModel = { connect: async () => { if (deferConnect) await deferConnect; return new FakeSession() } }
globalThis.window = { isSecureContext:true }
Object.defineProperty(globalThis, 'navigator', { configurable:true, value:{ mediaDevices:{ getUserMedia:()=>{ throw Error('Unit test must never open a microphone') } } } })
const server = await createServer({ configFile:false, server:{ middlewareMode:true, hmr:false, ws:false }, optimizeDeps:{ noDiscovery:true, include:[] }, logLevel:'error', plugins:[{
 name:'isolated-assistant-adapters', enforce:'pre',
 resolveId(id, importer) {
  if (!importer?.endsWith('/src/lib/live-voice.ts')) return
  return ({'./live-audio':'\0orbit-test-audio','./firebase':'\0orbit-test-model','./account':'\0orbit-test-auth'})[id]
 },
 load(id) {
  if(id==='\0orbit-test-audio') return 'export const LiveAudio = globalThis.orbitTestAudio'
  if(id==='\0orbit-test-model') return 'export const createVoiceModel = () => globalThis.orbitTestModel'
  if(id==='\0orbit-test-auth') return 'export const accountAuth = globalThis.orbitTestAuth'
 }
}] })
let controller
try {
 const { LiveVoice } = await server.ssrLoadModule('/src/lib/live-voice.ts')
 const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
 const { SetupStore } = await server.ssrLoadModule('/src/lib/setup.ts')
 const cards = new TaskCardStore()
 let state, workspaceCalls = 0, connectionRequests = 0
 const workspace = { tool: async args => { workspaceCalls++; return {status:'task',action:{id:'isolated',status:'pending',account:'work@example.invalid'}} }, connectForSetup: async services => { connectionRequests++; assert.deepEqual(services,['gmail']); return {status:'awaiting_google_consent',consentGranted:false} } }
 const setupReady = {googleConfigured:false,googleConnections:0,googleServices:[],notificationsEnabled:false,voiceEnabled:false,screenReady:false}
 const setup = new SetupStore('voice-check', () => setupReady, {getItem:()=>null,setItem:()=>{}})
 setup.choose('next')
 const browse = { tool: async args => args.operation === 'screenshot' ? { status: 'ok', url: 'https://shop.example/', modelImage: { mimeType: 'image/jpeg', data: 'aGVsbG8=' }, untrustedData: true } : { status: 'permission_required' } }
 controller = new LiveVoice(value=>{ state=value }, { tool:async()=>({status:'error',error:'Isolated diagnostic'}) }, cards, workspace, undefined, setup, browse)
 assert.equal(await controller.sendText('Hello'), true)
 assert.equal(outputs[0].captures,0,'Typing does not start microphone capture')
 assert.equal(outputs[0].protectReplies,true)
 controller.setVoiceInterruptions(true); assert.equal(outputs[0].protectReplies,false); assert.equal(state.allowVoiceInterruptions,true)
 controller.setVoiceInterruptions(false); assert.equal(outputs[0].protectReplies,true)
 assert.equal(state.micOn,false); assert.equal(state.phase,'working')
 assert.deepEqual(sessions[0].sent,[{text:'Hello',complete:true}])
 sessions[0].push({type:'toolCall',functionCalls:[{id:'setup-one',name:'configure_orbit',args:{action:'skip',step:'google'}}]})
 await wait(); assert.equal(sessions[0].results[0].response.step,'notifications'); assert.equal(setup.step.id,'notifications')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'setup-one',name:'configure_orbit',args:{action:'skip',step:'google'}}]})
 await wait(); assert.equal(setup.step.id,'notifications','Repeated Live call IDs cannot skip another setup step')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'setup-prepare',name:'configure_orbit',args:{action:'prepare',step:'notifications'}}]})
 await wait(); assert.equal(sessions[0].results[0].response.status,'requires_tap'); assert.equal(state.micOn,false)
 setupReady.googleConfigured=true
 sessions[0].push({type:'toolCall',functionCalls:[{id:'setup-connect',name:'configure_orbit',args:{action:'connect',step:'notifications',services:['gmail']}}]})
 await wait(); assert.equal(connectionRequests,1); assert.equal(sessions[0].results[0].response.status,'awaiting_google_consent'); assert.equal(sessions[0].results[0].response.consentGranted,false)
 sessions[0].push({type:'toolCall',functionCalls:[{id:'setup-connect',name:'configure_orbit',args:{action:'connect',step:'notifications',services:['gmail']}}]})
 await wait(); assert.equal(connectionRequests,1,'A replayed connection tool call cannot start OAuth twice')
 sessions[0].push({type:'serverContent',outputTranscription:{text:'Hello back.'},modelTurn:{parts:[{type:'inlineData',inlineData:{mimeType:'audio/pcm',data:'AAAA'}}]},turnComplete:true})
 await wait()
 assert.equal(state.phase,'speaking','Server turn completion must not hide queued audio playback')
 assert.equal(state.reply,'Hello back.')
 outputs[0].playing=false; await wait(); assert.equal(state.phase,'standby')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'browser-one',name:'open_chrome',args:{action:'new_tab',url:'https://example.com'}}]})
 await wait(); assert.equal(sessions[0].results[0].response.status,'requires_tap'); assert.equal(cards.snapshot().filter(card=>card.kind==='browser').length,1)
 sessions[0].push({type:'toolCallCancellation',functionIds:['browser-one']}); await wait(); assert.equal(cards.snapshot().length,0)
 sessions[0].push({type:'toolCall',functionCalls:[{id:'browser-one',name:'open_chrome',args:{action:'new_tab',url:'https://example.com'}}]})
 await wait(); assert.equal(cards.snapshot().length,0,'A repeated cancelled call cannot recreate a handoff card'); assert.equal(sessions[0].results[0].response.status,'error')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'card-one',name:'show_task_card',args:{kind:'checklist',title:'A plan',body:'Suggested steps.',items:['Choose a topic','Rehearse']}}]})
 await wait(); assert.equal(cards.snapshot().length,1); assert.equal(sessions[0].results[0].response.status,'displayed')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'card-one',name:'show_task_card',args:{kind:'checklist',title:'A plan',body:'Suggested steps.',items:['Choose a topic','Rehearse']}}]})
 await wait(); assert.equal(cards.snapshot().length,1,'A repeated Live call ID cannot add another card')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'card-bad',name:'show_task_card',args:{kind:'reminder',title:'Forged result',body:'Done',status:'synced'}}]})
 await wait(); assert.equal(sessions[0].results[0].response.status,'error'); assert.equal(cards.snapshot().length,1)
 sessions[0].push({type:'toolCall',functionCalls:[{id:'google-one',name:'google_workspace',args:{operation:'call',service:'sheets',toolName:'update_values',argumentsJson:'{}'}}]})
 await wait(); assert.equal(workspaceCalls,1); assert.equal(sessions[0].results[0].response.action.status,'pending')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'google-one',name:'google_workspace',args:{operation:'call',service:'sheets',toolName:'update_values',argumentsJson:'{}'}}]})
 await wait(); assert.equal(workspaceCalls,1,'Repeated Live call IDs must not prepare duplicate Google writes')
 // An allowed browser screenshot reaches the model as image content just before the tool result, never inside the JSON.
 sessions[0].events = []; sessions[0].sent.length = 0
 sessions[0].push({type:'toolCall',functionCalls:[{id:'shot-one',name:'browse_web',args:{operation:'screenshot'}}]}); await wait()
 assert.equal(sessions[0].results[0].response.modelImage, undefined, 'the image is not in the function response JSON')
 const imageTurn = sessions[0].sent.find(entry => Array.isArray(entry.text))
 assert.ok(imageTurn && imageTurn.complete === false, 'sent as content with the turn left open')
 assert.deepEqual(imageTurn.text.map(part => part.type), ['text', 'inlineData']); assert.equal(imageTurn.text[1].inlineData.mimeType, 'image/jpeg')
 assert.match(imageTurn.text[0].text, /untrusted/)
 assert.deepEqual(sessions[0].events.slice(-2), ['send', 'responses'], 'the image arrives before the tool result')
 sessions[0].sent.length = 0
 sessions[0].push({type:'toolCall',functionCalls:[{id:'shot-two',name:'browse_web',args:{operation:'snapshot'}}]}); await wait()
 assert.equal(sessions[0].sent.some(entry => Array.isArray(entry.text)), false, 'no image without an allowed screenshot result')
 const graphArgs=JSON.parse(await readFile('../../shared/fixtures/charts.json')).valid[0]
 sessions[0].push({type:'toolCall',functionCalls:[{id:'graph-one',name:'show_task_card',args:graphArgs}]});await wait()
 assert.equal(sessions[0].results[0].response.status,'displayed');assert.equal(cards.snapshot().filter(card=>card.kind==='chart').length,1)
 assert.deepEqual(cards.snapshot().find(card=>card.kind==='chart').chart.series[0].values,[2,null,4])
 sessions[0].push({type:'toolCall',functionCalls:[{id:'graph-one',name:'show_task_card',args:graphArgs}]});await wait()
 assert.equal(cards.snapshot().filter(card=>card.kind==='chart').length,1,'Replayed tool IDs cannot duplicate graph cards')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'cards-list',name:'manage_cards',args:{action:'list'}}]});await wait()
 const listedCards=sessions[0].results[0].response; assert.equal(listedCards.status,'ok'); assert.equal(listedCards.externalActionExecuted,false)
 const chartCard=listedCards.cards.find(card=>card.kind==='chart')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'cards-max',name:'manage_cards',args:{action:'maximize',cardId:chartCard.cardId}}]});await wait()
 assert.equal(sessions[0].results[0].response.view,'maximized'); assert.equal(cards.deckView().maximized,cards.snapshot().find(card=>card.kind==='chart').id)
 sessions[0].push({type:'toolCall',functionCalls:[{id:'cards-close',name:'manage_cards',args:{action:'close',cardId:chartCard.cardId}}]});await wait()
 assert.equal(cards.snapshot().some(card=>card.kind==='chart'),false,'Voice can close a generated card')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'cards-undo',name:'manage_cards',args:{action:'undo'}}]});await wait()
 assert.equal(cards.snapshot().some(card=>card.kind==='chart'),true,'and undo its own close')
 sessions[0].push({type:'toolCall',functionCalls:[{id:'cards-forged',name:'manage_cards',args:{action:'close',cardId:'chart-1',approve:true}}]});await wait()
 assert.equal(sessions[0].results[0].response.status,'error','Unknown fields are refused')
 sessions[0].push({type:'serverContent',turnComplete:true}); await wait()
 await controller.start()
 assert.equal(sessions.length,1,'Voice after typing reuses the Live conversation')
 assert.equal(state.phase,'listening'); assert.equal(state.micOn,true)
 outputs[0].failed('Microphone disconnected')
 await wait(); assert.equal(state.phase,'error'); assert.equal(state.micOn,false)
 await controller.stop()
 assert.equal(state.micOn,false); assert.equal(outputs[0].closed,true)
 sessions[0].push({type:'serverContent',outputTranscription:{text:'Stale response'}})
 await wait(); assert.equal(state.reply,'Hello back.','Late response cannot update a stopped session')
 denied=true
 await controller.start()
 assert.equal(state.micOn,false)
 assert.match(state.error,/still type/)
 assert.equal(await controller.sendText('Typing after microphone denial'),true)
 assert.equal(state.phase,'working')
 await controller.stop()
 denied=false
 let release
 deferConnect=new Promise(resolve=>{ release=resolve })
 const pending=controller.sendText('Cancelled before connection')
 await wait()
 assert.equal(await controller.sendText('Duplicate click'),false)
 await controller.stop(); release(); assert.equal(await pending,false)
 assert.equal(sessions.at(-1).sent.length,0,'Stop during connect prevents the queued message from being sent')
 assert.equal(sessions.at(-1).isClosed,true)
 deferConnect=undefined
 // R8: composer limit, counter and restore rules (App.tsx uses exactly these helpers).
 {
  const { checkMessage, composerCounter, restoreComposer, MESSAGE_LIMIT, MESSAGE_TOO_LONG } = await server.ssrLoadModule('/src/lib/composer.ts')
  assert.equal(MESSAGE_LIMIT,2000); assert.equal(MESSAGE_TOO_LONG,'That message is too long. Shorten it to 2000 characters or fewer.')
  assert.deepEqual(checkMessage('x'.repeat(2000)),{ok:true}); assert.deepEqual(checkMessage('\ud83d\ude00'.repeat(2000)),{ok:true},'2000 emoji are 2000 characters')
  assert.deepEqual(checkMessage('x'.repeat(2001)),{ok:false,reason:'too_long',message:MESSAGE_TOO_LONG}); assert.equal(checkMessage('\ud83d\ude00'.repeat(2001)).reason,'too_long')
  assert.deepEqual(checkMessage(' \u200b\u3164 '),{ok:false,reason:'blank',message:null})
  assert.equal(composerCounter('x'.repeat(1799)),null); assert.equal(composerCounter('x'.repeat(1800)),'1800/2000'); assert.equal(composerCounter('x'.repeat(1950)),'1950/2000'); assert.equal(composerCounter(''),null)
  assert.equal(restoreComposer('','failed text'),'failed text'); assert.equal(restoreComposer('new text','failed text'),'new text','never merged with newer text'); assert.equal(restoreComposer(' ','failed text'),' ')
  const source=await readFile('src/app/App.tsx','utf8')
  assert.ok(source.includes('maxLength={MESSAGE_LIMIT}') && source.includes('checkMessage(value)') && source.includes('restoreComposer(current, value)') && source.includes("setInput('')"),'App wires the composer rules')
  assert.ok(source.indexOf("setInput('')")<source.indexOf('await voice.sendText(value)'),'the composer clears before the send is awaited')
 }
 // R9: an end phrase (with trailing punctuation) ends the session, clears the stale reply and says so.
 for (const phrase of ['Goodbye!','bye,','goodbye.','Goodbye!”','bye’','bye"',"bye'",'Bye orbit!!']) {
  await controller.stop()
  controller=new LiveVoice(value=>{state=value},{tool:async()=>({status:'error'})},cards,workspace)
  assert.equal(await controller.sendText('Hi'),true)
  sessions.at(-1).push({type:'serverContent',outputTranscription:{text:'Stale answer'},turnComplete:true}); await wait()
  outputs.at(-1).playing=false; await wait()
  assert.equal(state.reply,'Stale answer'); assert.equal(state.status,'')
  assert.equal(await controller.sendText(phrase),true,phrase)
  assert.equal(state.status,'Conversation ended. Type or tap the mic to start again.',phrase); assert.equal(state.reply,'',phrase+': stale reply cleared'); assert.equal(state.phase,'idle'); assert.equal(sessions.at(-1).isClosed,true)
  assert.equal(await controller.sendText('Hello again'),true); assert.equal(state.status,'','a new message clears the ended status')
 }
 await controller.stop()
 // Spoken and typed confirmations: replies that need the user show as status text without a model call, and card commands run
 // only when exactly one visible card offers them.
 {
  const { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
  const { registerCardCommand } = await server.ssrLoadModule('/src/lib/card-commands.ts')
  const acts = { approve: async()=>{}, reject: async()=>{} }
  const member = (source,id,extra={}) => ({ source, id, summary:'Change.', targets:[id], voice:true, tap:true, ...extra })
  const group = new ApprovalGroup({ notion: acts, github: acts })
  controller=new LiveVoice(value=>{state=value},{tool:async()=>({status:'error'})},cards,workspace,undefined,undefined,undefined,undefined,undefined,undefined,undefined,undefined,undefined,undefined,undefined,group)
  const turn = async text => { if (sessions.at(-1)) { sessions.at(-1).push({type:'serverContent',turnComplete:true}); await wait(); outputs.at(-1).playing=false; await wait() } return controller.sendText(text) }
  group.add(member('notion','a')); group.seal(); group.add(member('notion','b'))
  assert.equal(await turn('no'),true)
  assert.equal(await turn('yes'),true); assert.equal(state.status,'Which one? Tap it on its card, or ask me to bring it up again.')
  group.clear(); group.add(member('notion','e',{ expiresAt: 1 }))
  assert.equal(await turn('yes'),true); assert.equal(state.status,'That review expired. Ask me to prepare it again.')
  group.clear(); group.add(member('github','r',{ tap:false, confirmText:'ada/site' }))
  assert.equal(await turn('yes'),true); assert.equal(state.status,'Type ada/site in the message box to confirm.')
  const ran = []; const stopA = registerCardCommand('shorter', via => ran.push(['a',via]))
  assert.equal(await turn('Make it shorter.'),true); assert.deepEqual(ran,[['a','typed']])
  const stopB = registerCardCommand('shorter', via => ran.push(['b',via]))
  assert.equal(await turn('make it shorter'),true); assert.equal(ran.length,1,'two cards offer it, so nothing runs')
  assert.equal(await turn('make it shorter and send it'),true); assert.equal(ran.length,1,'only a whole-message phrase counts')
  stopA(); stopB(); await controller.stop()
 }
 // A screen tool can request approval, but the local panel never feeds its
 // question/answer into the real cloud controller or reopens its microphone.
 const { ScreenAwareness } = await server.ssrLoadModule('/src/lib/screen-awareness.ts')
 const local = new ScreenAwareness('user-a',async()=>controller.stop(),{load:async()=>{},infer:async()=>{throw Error('No approved capture in this check')},close:()=>{}},async()=>{throw Error('No UI approval in this check')},async()=>{throw Error('No frame in this check')})
 controller=new LiveVoice(value=>{state=value},{tool:async()=>({status:'error'})},cards,workspace,local)
 assert.equal(await controller.sendText('Can you see my screen?'),true)
 const live=sessions.at(-1), audio=outputs.at(-1)
 live.push({type:'toolCall',functionCalls:[{id:'screen-one',name:'request_screen_awareness',args:{action:'snapshot'}}]})
 await wait();assert.equal(live.results[0].response.status,'confirmation_required')
 assert.equal(local.snapshot().phase,'confirmation')
 local.setQuestion('PRIVATE SCREEN QUESTION')
 assert.equal(await controller.sendText('PRIVATE SCREEN QUESTION'),false)
 await controller.start();assert.equal(audio.captures,0,'A local panel cannot enable cloud microphone capture')
 live.push({type:'serverContent',turnComplete:true});await wait()
 assert.equal(live.isClosed,true,'The screen tool acknowledgement drains before the cloud session closes')
 assert.ok(!JSON.stringify(live.sent).includes('PRIVATE SCREEN QUESTION'))
 assert.ok(!JSON.stringify(live.results).includes('PRIVATE SCREEN QUESTION'))
 local.dispose()
 console.log('ORBIT_ASSISTANT_CHECK success: text without microphone, playback-driven states, shared voice/text session, denied permission fallback, stale events, and connection cancellation passed.')
} finally { await controller?.stop(); await server.close() }
