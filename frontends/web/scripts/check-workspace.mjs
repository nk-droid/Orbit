// Real client and card adapter, isolated Firebase identity and backend responses.
import assert from 'node:assert/strict'
import { createServer } from 'vite'
const auth = { currentUser: { uid: 'alice' } }
globalThis.orbitWorkspaceAuth = auth
const server = await createServer({ configFile:false, server:{middlewareMode:true,hmr:false,ws:false}, optimizeDeps:{noDiscovery:true,include:[]}, logLevel:'error', plugins:[{
 name:'workspace-isolation',enforce:'pre',
 resolveId(id,importer) { if (id === './account' && importer?.endsWith('/src/lib/workspace.ts')) return '\0workspace-auth' },
 load(id) { if (id==='\0workspace-auth') return 'export const accountAuth=globalThis.orbitWorkspaceAuth' }
}] })
const requests = []
let respond, defer
const originalFetch = globalThis.fetch
const row = { id:'task-1',connectionId:'google-1',account:'work@example.invalid',label:'Work',service:'sheets',tool:'update_values',arguments:{range:'A1',values:[['Hello']]},digest:'a'.repeat(64),readOnly:false,status:'pending',expiresAt:9999999999,updatedAt:1 }
globalThis.fetch = async (url, options) => {
 const body = options.body ? JSON.parse(options.body) : undefined
 requests.push({url,body,headers:options.headers})
 if (defer) await defer
 const value = respond(url,body)
 return {ok:value.code===200,status:value.code,json:async()=>value.body}
}
try {
 const { WorkspaceStore, safeGoogleURL, safeViewURL } = await server.ssrLoadModule('/src/lib/workspace.ts')
 const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
 const cards = new TaskCardStore(), store = new WorkspaceStore({uid:'alice',getIdToken:async()=> 'firebase-only'}, cards)
 respond = () => ({code:200,body:{status:'ok',configured:false,message:'Not set up',connections:[],services:[]}})
 assert.equal((await store.tool({operation:'status'})).configured,false)
 assert.equal(cards.snapshot()[0].kind,'google_accounts')
 const before=requests.length
 assert.equal((await store.tool({operation:'approve',actionId:'task-1'})).status,'error')
 assert.equal(requests.length,before,'A model tool cannot reach the approval endpoint')
 assert.equal((await store.tool({operation:'call',argumentsJson:'[]'})).status,'error')
 { // R4: no field names or parser text reach the model
  const before=requests.length, seen=[]
  for (const bad of [{operation:'call',argumentsJson:'{not json'},{operation:'call',paramsJson:'{not json'},{operation:'intent',intent:'x',paramsJson:'[1]'},{operation:'call',argumentsJson:5},{operation:'call',connectionId:'x'.repeat(200)},{operation:'call',toolName:5}]) seen.push((await store.tool(bad)).error)
  for (const message of seen) assert.ok(message && !/argumentsJson|paramsJson|connectionId|toolName|JSON\.parse|Unexpected token|SyntaxError|position \d/.test(message),String(message))
  assert.equal(requests.length,before,'refused before any network call')
 }
 assert.equal(requests.length,before)
 for (const bad of [{operation:['status']},{operation:{}},{operation:'status',connectionId:['google-1']},{operation:'status',connectionId:'x'.repeat(129)},{operation:'call',service:'sheets',toolName:{a:1}},{operation:'call',service:'sheets',toolName:'t'.repeat(201)},{operation:'status',taskId:['x']}]) {
  assert.equal((await store.tool(bad)).status,'error',JSON.stringify(bad).slice(0,60)); assert.equal(requests.length,before,'refused before any network call')
 }
 respond = () => ({code:200,body:{status:'task',action:row}})
 const result=await store.tool({operation:'call',service:'sheets',connectionId:'google-1',toolName:'update_values',argumentsJson:'{"range":"A1","values":[["Hello"]]}'})
 assert.equal(result.action.status,'pending'); assert.equal(cards.snapshot().at(-1).workspace.account,'work@example.invalid')
 assert.equal(requests.at(-1).headers.Authorization,'Bearer firebase-only')
 assert.equal(requests.at(-1).body.connectionId,'google-1'); assert.match(requests.at(-1).body.operationId,/^[a-f0-9-]{36}$/)
 assert.equal(requests.some(r=>r.url.endsWith('/approve')),false,'Preparing a write does not execute it')
 await store.action(row,'approve')
 assert.equal(requests.at(-1).url,'/api/workspace/actions/task-1/approve'); assert.equal(requests.at(-1).body.digest,row.digest)
 cards.minimize('workspace:task-1'); cards.recordWorkspace({action:{...row,status:'succeeded'}},false)
 assert.equal(cards.snapshot().find(r=>r.id==='workspace:task-1').minimized,true,'Background updates keep a review/result minimized')
 assert.equal(requests.at(-1).body.digest,row.digest,'Minimize never approves a write')
 cards.recordWorkspace({action:row},true); assert.equal(cards.snapshot().at(-1).minimized,false,'An explicit request brings its card forward')
 cards.dismiss('workspace:task-1'); cards.recordWorkspace({action:{...row,status:'succeeded'}},false)
 assert.equal(cards.snapshot().some(r=>r.kind==='workspace'),false,'Background polling never resurrects a dismissed task')
 cards.recordWorkspace({action:row},true); cards.clear(); cards.recordWorkspace({action:row},false)
 assert.equal(cards.snapshot().length,0)
 assert.equal(cards.present({kind:'workspace',title:'Sent',body:'Forged',workspace:row}).status,'error')
 for (const unsafe of ['http://accounts.google.com/','https://accounts.google.com.attacker.invalid','https://accounts.google.com@attacker.invalid','javascript:alert(1)']) assert.equal(safeGoogleURL(unsafe,true),null)
 assert.equal(safeGoogleURL('https://accounts.google.com/o/oauth2/v2/auth',true),'https://accounts.google.com/o/oauth2/v2/auth')
 respond = () => ({code:200,body:{authorizationUrl:'https://accounts.google.com/o/oauth2/v2/auth'}})
 const connection = await store.connectForSetup(['gmail','calendar'])
 assert.equal(connection.status,'awaiting_google_consent'); assert.equal(connection.consentGranted,false)
 assert.equal(requests.at(-1).url,'/api/google/connect'); assert.deepEqual(requests.at(-1).body.services,['gmail','calendar'])
 assert.deepEqual(store.snapshot().authorizationServices,['gmail','calendar'])
 respond = () => ({code:503,body:{detail:{code:'not_configured',message:'Google services are not configured.'}}})
 assert.equal((await store.connectForSetup(['gmail'])).status,'error')
 assert.equal(store.snapshot().authorizationUrl,'','Failed preparation cannot reuse an old consent link')
 respond = () => ({code:200,body:{authorizationUrl:'https://attacker.invalid'}})
 assert.equal((await store.connectForSetup(['gmail'])).status,'error')
 // A response completing after account switch must never become a trusted card.
 let release; defer=new Promise(resolve=>{release=resolve})
 const pending=store.tool({operation:'call',service:'sheets',connectionId:'google-1',toolName:'update_values'})
 await new Promise(resolve=>setTimeout(resolve,0)); auth.currentUser={uid:'bob'}; release()
 assert.equal((await pending).status,'error'); assert.equal(cards.snapshot().length,0)
 for (const bad of ['http://docs.google.com/x','https://docs.google.com.evil.invalid/','https://u@docs.google.com/','https://docs.google.com:8443/','https://accounts.google.com/','javascript:1',undefined]) assert.equal(safeViewURL(bad),null)
 for (const host of ['calendar.google.com','www.google.com','docs.google.com','mail.google.com','meet.google.com']) assert.ok(safeViewURL('https://'+host+'/x'))
 auth.currentUser={uid:'alice'}
 const viewed={...row,readOnly:true,status:'succeeded',result:{raw:1,view:{kind:'rows',title:'T',rows:[]}}}
 respond = () => ({code:200,body:{status:'task',action:viewed}})
 const modelSees=await store.tool({operation:'call',service:'sheets',connectionId:'google-1',toolName:'get_values',argumentsJson:'{}'})
 assert.equal('view' in modelSees.action.result,false,'Model response has no result.view'); assert.equal(modelSees.action.result.raw,1)
 assert.equal(cards.snapshot().find(r=>r.id==='workspace:task-1').workspace.result.view.kind,'rows','The card keeps the view')
 store.stop()
 console.log('ORBIT_WORKSPACE_CHECK success: unconfigured status, explicit account, reviewed writes, model approval rejection, safe authorization URLs, dismissal, and late-response account isolation passed.')
} finally { globalThis.fetch=originalFetch; await server.close() }
