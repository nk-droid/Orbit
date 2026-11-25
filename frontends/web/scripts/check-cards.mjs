import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const server = await createServer({ configFile:false, server:{middlewareMode:true, hmr:false, ws:false}, optimizeDeps:{noDiscovery:true,include:[]}, logLevel:'error' })
try {
 const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
 const cards = new TaskCardStore()
 const fixture=JSON.parse(await readFile('../../shared/fixtures/charts.json'))
 for(const args of fixture.valid) assert.equal(cards.present(args).status,'displayed')
 for(const args of [...fixture.invalid,...fixture.invalidCards]) assert.equal(cards.present(args).status,'error')
 const { chartData, chartDomain }=await server.ssrLoadModule('/src/lib/chart-data.ts')
 for(const value of [NaN,Infinity,-Infinity]) assert.throws(()=>chartData({...fixture.valid[0].chart,series:[{name:'Invalid',values:[value,1,2]}]}))
 const zero=chartData({...fixture.valid[0].chart,series:[{name:'Zero',values:[0,0,0]}]});assert.deepEqual(chartDomain(zero),[-1,1])
 const literal=cards.present({...fixture.valid[0],chart:{...fixture.valid[0].chart,labels:['<script>','Tue','Wed']}})
 assert.equal(literal.status,'displayed');assert.equal(cards.snapshot().at(-1).chart.labels[0],'<script>')
 cards.minimize(literal.cardId);cards.restore(literal.cardId);assert.ok(cards.snapshot().at(-1).chart)
 cards.clear()
 const good = { kind:'checklist', title:'A short presentation', body:'Suggested preparation steps.', items:['Choose a topic','Rehearse once'] }
 const shown = cards.present(good)
 assert.equal(shown.status,'displayed'); assert.equal(shown.externalActionExecuted,false); assert.equal(shown.localOnly,true)
 const id = shown.cardId
 cards.toggle(id,0); assert.deepEqual(cards.snapshot()[0].checked,[0])
 cards.toggle(id,0); assert.deepEqual(cards.snapshot()[0].checked,[])
 cards.toggle(id,-1); cards.toggle(id,99); assert.deepEqual(cards.snapshot()[0].checked,[])
 for (const invalid of [
  {...good,kind:'reminder'}, {...good,reminderIds:['another-account']}, {...good,status:'synced'}, {...good,actions:[{url:'javascript:alert(1)'}]},
  {...good,title:' '}, {...good,title:'x'.repeat(121)}, {...good,body:'x'.repeat(1201)}, {...good,items:[]}, {...good,items:['x'.repeat(201)]},
  {...good,items:Array(13).fill('step')}, {...good,items:[42]}, {...good,kind:'note'}, {...good,items:null}
 ]) assert.equal(cards.present(invalid).status,'error')
 assert.equal(cards.snapshot().length,1,'Invalid payloads never add cards')
 cards.present({kind:'note',title:'Literal text',body:'<script>alert(1)</script>'})
 assert.equal(cards.snapshot().at(-1).body,'<script>alert(1)</script>','The renderer receives plain text, never executable markup')
 const reminder = {id:'owned-reminder',title:'Stretch',revision:1,status:'pending'}
 const reminders = { snapshot:()=>({items:[reminder]}) }
 cards.recordReminder({action:'create'},{status:'synced',reminder:{id:'someone-else'}},reminders)
 assert.equal(cards.snapshot().some(card=>card.kind==='reminder'),false,'Unknown reminder IDs cannot create authoritative cards')
 cards.recordReminder({action:'create'},{status:'queued',reminder},reminders)
 cards.recordReminder({action:'edit'},{status:'synced',reminder},reminders)
 assert.equal(cards.snapshot().filter(card=>card.kind==='reminder').length,1,'Updates reuse the card for the same reminder')
 cards.recordReminder({action:'list'},{items:[reminder,{id:'someone-else'}],complete:false,nextOffset:50},reminders)
 const list = cards.snapshot().find(card=>card.kind==='reminder_list')
 assert.deepEqual(list.reminderIds,['owned-reminder']); assert.equal(list.status,'cache'); assert.equal(list.nextOffset,50)
 cards.recordReminder({action:'edit'},{status:'conflict',error:'Changed on another device'},reminders)
 assert.equal(cards.snapshot().at(-1).kind,'result'); assert.equal(cards.snapshot().at(-1).status,'conflict')
 cards.minimize('reminder:owned-reminder')
 assert.equal(cards.snapshot().find(card=>card.id==='reminder:owned-reminder').minimized,true)
 cards.recordReminder({action:'edit'},{status:'synced',reminder},reminders,false)
 assert.equal(cards.snapshot().find(card=>card.id==='reminder:owned-reminder').minimized,true,'Refreshing an owned result must preserve its background position')
 cards.restore('reminder:owned-reminder'); assert.equal(cards.snapshot().at(-1).minimized,false)
 assert.equal(reminder.status,'pending','Minimizing/restoring is presentation only')
 cards.dismiss('reminder:owned-reminder'); assert.equal(reminder.status,'pending','Dismissing a card never cancels a reminder')
 for(let i=0;i<20;i++) cards.present({kind:'note',title:`Note ${i}`,body:'Session only.'})
 assert.equal(cards.snapshot().length,16,'No card closes automatically; generated cards stop at the hard cap')
 cards.clear(); assert.equal(cards.snapshot().length,0); assert.equal(reminder.status,'pending')
 // Shared deck rules (spec: .kiro/specs/card-controls) replayed from the reference fixture.
 const { CardDeck, needsAttention } = await server.ssrLoadModule('/src/lib/card-deck.ts')
 const deckFixture = JSON.parse(await readFile('../../shared/fixtures/card-deck.json'))
 const adapter = { id:c=>c.id, attention:c=>c.attention, trusted:c=>c.trusted, minimized:c=>c.minimized===true, withMinimized:(c,minimized)=>({...c,minimized}) }
 const apply = (deck, step) => step.op==='add' ? deck.add(step.card, step.explicit) : ['minimize','restore','maximize'].includes(step.op) ? deck[step.op](step.id)
  : step.op==='close' ? deck.close(step.id, step.by) : step.op==='closeAll' ? deck.closeAll(step.by) : step.op==='undo' ? deck.undo(step.by) : deck[step.op]()
 for (const sequence of deckFixture.sequences) {
  const deck = new CardDeck(adapter)
  sequence.steps.forEach((step, index) => {
   assert.deepEqual(apply(deck, step), step.expect, `${sequence.name} · step ${index + 1} result`)
   assert.deepEqual(deck.state(), step.state, `${sequence.name} · step ${index + 1} state`)
  })
 }
 for (const vector of deckFixture.attention) assert.equal(needsAttention(vector.kind, vector.status, vector.submitted === true), vector.expect, JSON.stringify(vector))
 // Seeded random property: one maximized card at most, no card closed by an add, attention cards never model-closed, undo exact, generated cards capped.
 let seed = 20261119; const random = n => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed % n }
 for (let run = 0; run < 300; run++) {
  const deck = new CardDeck(adapter)
  for (let step = 0; step < 40; step++) {
   const ids = deck.items.map(c=>c.id), pick = () => ids.length ? ids[random(ids.length)] : 'none', by = random(2) ? 'user' : 'model'
   const before = JSON.stringify(deck.state()), attention = new Set(deck.items.filter(c=>c.attention).map(c=>c.id))
   const op = random(10), target = pick()
   let result
   const kept = deck.items.map(c=>c.id)
   if (op < 4) result = deck.add({ id:`k${random(30)}`, kind:'note', title:'x', attention: random(4) === 0, trusted: random(2) === 0 }, random(3) === 0)
   else if (op === 4) result = deck.minimize(target); else if (op === 5) result = deck.maximize(target)
   else if (op === 6) { result = deck.close(target, by); if (result.result === 'closed') { assert.notEqual(by === 'model' && attention.has(target), true); const undone = deck.undo('user'); assert.equal(undone.result, 'restored'); assert.equal(JSON.stringify({...deck.state(), undo:null}), JSON.stringify({...JSON.parse(before), undo:null}), 'undo restores the exact deck'); deck.close(target, by) } }
   else if (op === 7) result = deck.closeAll(by); else if (op === 8) result = deck.undo(by); else result = random(2) ? deck.minimizeAll() : deck.restoreAll()
   if (op < 4) for (const id of kept) assert.ok(deck.items.some(c=>c.id===id), 'adding a card never closes another')
   if (op === 7) for (const id of attention) assert.ok(deck.items.some(c=>c.id===id), 'close all keeps cards that need the user')
   assert.ok(deck.maximized === null || deck.items.some(c=>c.id===deck.maximized))
   assert.ok(deck.items.filter(c=>!c.trusted).length <= 16, 'generated cards stop at the hard cap')
  }
 }
 // The assistant's manage_cards: opaque IDs, no card bodies, can't close what needs the user.
 const managed = new TaskCardStore()
 managed.present({kind:'note',title:'Groceries',body:'Private body text'})
 managed.recordWorkspace({action:{id:'w1',digest:'d'.repeat(64),status:'pending',readOnly:false}})
 managed.recordWorkflow('run','r1','Price check','waiting_approval')
 for (const action of [['list'],{},1,null,'toString']) assert.equal(managed.manage({action}).status,'error','a non-string or inherited action is refused: '+JSON.stringify(action))
 const listed = managed.manage({action:'list'})
 assert.equal(listed.externalActionExecuted,false); assert.equal(JSON.stringify(listed).includes('Private body text'),false,'Lists never include card bodies')
 assert.ok(listed.cards.every(c=>/^c[0-9a-f]{10}$/.test(c.cardId)),'Card IDs are opaque')
 assert.equal(JSON.stringify(listed).includes('workspace:w1'),false)
 const google = listed.cards.find(c=>c.kind==='workspace'), note = listed.cards.find(c=>c.kind==='note')
 assert.equal(google.needsAttention,true)
 assert.equal(managed.manage({action:'close',cardId:google.cardId}).status,'needs_user')
 assert.equal(managed.manage({action:'minimize',cardId:google.cardId}).status,'ok')
 assert.equal(managed.snapshot().find(c=>c.id==='workspace:w1').minimized,true)
 assert.equal(managed.manage({action:'maximize',cardId:note.cardId}).status,'ok'); assert.equal(managed.deckView().maximized,managed.snapshot().find(c=>c.kind==='note').id)
 assert.equal(managed.manage({action:'close_all'}).remaining,2,'close_all keeps the Google review and the waiting run')
 assert.equal(managed.manage({action:'undo'}).status,'ok'); assert.ok(managed.snapshot().some(c=>c.kind==='note'))
 managed.dismiss(managed.snapshot().find(c=>c.kind==='note').id)
 assert.equal(managed.manage({action:'undo'}).status,'nothing','The model can only undo its own close'); assert.equal(managed.undo().result,'restored')
 // check and uncheck: a checklist card, a 1-based item, strict validation (voice-first spec item 19).
 {
  const list=new TaskCardStore(); list.present({kind:'checklist',title:'Trip',body:'Pack',items:['Passport','Charger','Tickets']}); list.present({kind:'note',title:'Aside',body:'x'})
  const rows=list.manage({action:'list'}).cards, check=rows.find(c=>c.kind==='checklist'), aside=rows.find(c=>c.kind==='note')
  assert.deepEqual(list.manage({action:'check',cardId:check.cardId,item:2}),{status:'ok',cardId:check.cardId,item:2,checked:true,localOnly:true,externalActionExecuted:false})
  assert.deepEqual(list.snapshot().find(c=>c.kind==='checklist').checked,[1])
  assert.equal(list.manage({action:'check',cardId:check.cardId,item:2}).checked,true,'checking a checked item keeps it checked')
  assert.deepEqual(list.snapshot().find(c=>c.kind==='checklist').checked,[1])
  assert.deepEqual(list.manage({action:'uncheck',cardId:check.cardId,item:2}).checked,false); assert.deepEqual(list.snapshot().find(c=>c.kind==='checklist').checked,[])
  for (const bad of [{action:'check',cardId:check.cardId},{action:'check',cardId:check.cardId,item:0},{action:'check',cardId:check.cardId,item:4},{action:'uncheck',cardId:check.cardId,item:1.5},{action:'check',cardId:check.cardId,item:'1'},{action:'check',cardId:aside.cardId,item:1}]) assert.equal(list.manage(bad).status,'error',JSON.stringify(bad))
  assert.equal(list.manage({action:'check',cardId:'cdeadbeef00',item:1}).status,'not_found')
  const { isEndPhrase }=await server.ssrLoadModule('/src/lib/end-phrase.ts')
  for (const yes of ['bye,','goodbye.”','Goodbye!’','bye "','bye\'','Goodbye ,','Goodbye!','that\'s all.','  THAT’S ALL  ','"bye orbit"','End   conversation?']) assert.equal(isEndPhrase(yes),true,yes)
  for (const no of ['goodbye to my old job','stop','',undefined,'bye for now orbit please']) assert.equal(isEndPhrase(no),false,String(no))
 }
 for (const bad of [{action:'close',cardId:'workspace:w1'},{action:'close',cardId:'cdeadbeef00'}]) assert.equal(managed.manage(bad).status,'not_found')
 for (const bad of [{action:'approve'},{action:'list',digest:'x'},{action:'close',cardId:note.cardId,force:true}]) assert.equal(managed.manage(bad).status,'error')
 for (let i=0;i<20;i++) managed.present({kind:'note',title:`N${i}`,body:'x'})
 assert.ok(managed.snapshot().some(c=>c.id==='workspace:w1') && managed.snapshot().some(c=>c.id==='workflow-run:r1'),'Cards that need the user are never evicted')
 // R10: item numbers are integer-valued numbers only (2 and 2.0 are the same JSON number).
 {
  const list=new TaskCardStore(); list.present({kind:'checklist',title:'Trip',body:'Pack',items:['Passport','Charger','Tickets']})
  const id=list.manage({action:'list'}).cards.find(c=>c.kind==='checklist').cardId
  assert.equal(list.manage({action:'check',cardId:id,item:2}).status,'ok'); assert.equal(list.manage({action:'check',cardId:id,item:JSON.parse('3.0')}).status,'ok')
  assert.deepEqual(list.snapshot().find(c=>c.kind==='checklist').checked,[1,2])
  for (const item of [2.5,NaN,Infinity,-1,0,-0.0,'2',null,[2],{},true,4,1e21]) assert.equal(list.manage({action:'uncheck',cardId:id,item}).status,'error',String(item))
  assert.deepEqual(list.snapshot().find(c=>c.kind==='checklist').checked,[1,2],'Refused item numbers change nothing')
 }
 // R11: the Upcoming reminders card never lists cancelled or completed reminders, even after they change.
 {
  const items=[{id:'a',title:'Open',revision:1,status:'pending',dueAt:'2030-01-01T00:00:00.000Z'},{id:'b',title:'Done',revision:1,status:'completed',dueAt:'2030-01-01T00:00:00.000Z'},{id:'c',title:'Gone',revision:1,status:'cancelled',dueAt:'2030-01-01T00:00:00.000Z'}]
  const store={snapshot:()=>({items})}, deck=new TaskCardStore()
  deck.recordReminder({action:'list'},{items,complete:true,nextOffset:null},store)
  assert.deepEqual(deck.snapshot().find(c=>c.kind==='reminder_list').reminderIds,['a'],'upcoming list holds pending reminders only')
  deck.recordReminder({action:'list',includeHistory:true},{items,complete:true,nextOffset:null},store)
  const history=deck.snapshot().find(c=>c.kind==='reminder_list'); assert.equal(history.title,'Your reminders'); assert.deepEqual(history.reminderIds,['a','b','c'])
 }
 // R5: blank means nothing visible; limits count code points; truncation never splits a surrogate pair or a grapheme.
 for (const blank of ['\u200b','\u3164','\u115f\u1160','\uffa0 \u2060','\ufeff',' \u00ad ']) { assert.equal(cards.present({kind:'note',title:blank,body:'x'}).status,'error',JSON.stringify(blank)); assert.equal(cards.present({kind:'note',title:'t',body:blank}).status,'error') }
 assert.equal(cards.present({kind:'note',title:'\ud83d\ude00'.repeat(120),body:'x'}).status,'displayed','120 emoji are 120 characters'); assert.equal(cards.present({kind:'note',title:'\ud83d\ude00'.repeat(121),body:'x'}).status,'error')
 {
  const { truncate, codePointLength, isBlank, stripInvisible }=await server.ssrLoadModule('/src/lib/text.ts')
  assert.equal(truncate('\ud83d\ude00'.repeat(5),3),'\ud83d\ude00'.repeat(3)); assert.equal(codePointLength('\ud83d\ude00a'),2); assert.equal(truncate('abc',5),'abc'); assert.equal(truncate('abc',0),'')
  for (let n=0;n<8;n++) assert.ok(!/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/.test(truncate('a\ud83d\ude00b\ud83c\uddee\ud83c\uddf3\ud83d\udc68\u200d\ud83d\udc69\u200d\ud83d\udc67',n)),'no lone surrogate at '+n)
  if (typeof Intl.Segmenter==='function') { assert.equal(truncate('a\ud83c\uddee\ud83c\uddf3b',2),'a','a flag (two code points) is not cut in half'); assert.equal(truncate('e\u0301e\u0301',3),'e\u0301') }
  assert.equal(isBlank('\u200b'),true); assert.equal(isBlank('a'),false); assert.equal(isBlank(5),true); assert.equal(stripInvisible('a\u200bb\u3164c'),'abc')
 }
 console.log('ORBIT_CARDS_CHECK success: validation, local checklists, trusted reminder projection, update deduplication, pagination, bounded deck, dismissal, shared deck fixture, 300 random deck runs and manage_cards safety passed.')
} finally { await server.close() }
