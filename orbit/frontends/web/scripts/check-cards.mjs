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
 assert.equal(cards.snapshot().length,8,'The deck is bounded')
 cards.clear(); assert.equal(cards.snapshot().length,0); assert.equal(reminder.status,'pending')
 console.log('ORBIT_CARDS_CHECK success: validation, local checklists, trusted reminder projection, update deduplication, pagination, bounded deck, and dismissal passed.')
} finally { await server.close() }
