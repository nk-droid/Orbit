// Isolated component DOM: exercise the real App gate without accounts or hardware.
import assert from 'node:assert/strict'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><div id="root"></div>', {url:'http://orbit.test'})
for (const key of ['window','document','HTMLElement','Element','Node','localStorage']) globalThis[key] = dom.window[key]
Object.defineProperty(globalThis,'navigator',{configurable:true,value:dom.window.navigator})
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const {createRoot} = await import('react-dom/client')
const server = await createServer({configFile:false,server:{middlewareMode:true,hmr:false,ws:false},optimizeDeps:{noDiscovery:true,include:[]},logLevel:'error',plugins:[{
  name:'isolated-onboarding-services', enforce:'pre',
  resolveId(id,importer) {
    if (!importer?.endsWith('/src/app/App.tsx') && !(importer?.endsWith('/SetupCard.tsx') && id==='../lib/workspace')) return
    const modules = {'./AccountGate':'accountGate','../lib/account':'account','../lib/use-live-voice':'voice','../lib/reminders':'reminders','../lib/workspace':'workspace','../lib/screen-awareness':'screen','../lib/browser-actions':'browser','./TaskCards':'cards','./ScreenAwareness':'screenPanel'}
    if (modules[id]) return '\0onboarding-'+modules[id]
  },
  load(id) {
    if(id==='\0onboarding-accountGate') return 'export default function Gate({children}) {return children({uid:"new-user",displayName:"Nidhish Kumar",email:"user@example.invalid",emailVerified:true})}'
    if(id==='\0onboarding-account') return 'export const signOutAccount=async()=>{};export const accountError=String'
    if(id==='\0onboarding-voice') return 'export const useLiveVoice=()=>globalThis.onboardingVoice'
    if(id==='\0onboarding-reminders') return 'export class ReminderStore {state={items:[],queue:[],message:"",online:true};snapshot=()=>this.state;subscribe=()=>()=>{};start(){};stop(){};enableAlerts=async()=>{};sync=async()=>{}}'
    if(id==='\0onboarding-workspace') return 'export const googleServices={gmail:"Gmail",chat:"Google Chat",calendar:"Google Calendar",docs:"Google Docs",sheets:"Google Sheets"};export class WorkspaceStore{state={busy:false,error:"",selected:"",authorizationUrl:"",authorizationServices:[],status:{configured:false,connections:[]}};snapshot=()=>this.state;subscribe=()=>()=>{};start(){};stop(){};refresh=async()=>{}}'
    if(id==='\0onboarding-screen') return 'export class ScreenAwareness {state={phase:"idle",ready:false,approved:false};snapshot=()=>this.state;subscribe=()=>()=>{};stop(){};dispose(){};request(){};privateMode=false}; export const screenGroupActions=()=>({approve:async()=>{},reject:async()=>{}}); export const attachScreenGroup=()=>()=>{}'
    if(id==='\0onboarding-browser') return 'export class BrowserActions{tool(){return {status:"requires_tap"}}};export const browserPlatform=()=>"web"'
    if(id==='\0onboarding-cards') return 'export default function Cards(){return null};export function TaskCardShelf(){return null};export function CardUndo(){return null}'
    if(id==='\0onboarding-screenPanel') return 'export default function ScreenPanel(){return null}'
  },
}]})
let micStarts=0,stops=0
globalThis.onboardingVoice = {phase:'idle',micOn:false,reply:'',error:null,allowVoiceInterruptions:false,setVoiceInterruptions:()=>{},start:async()=>{micStarts++},startOnboarding:async()=>{micStarts++},stop:async()=>{stops++},sendText:async()=>true}
const container=document.getElementById('root'), root=createRoot(container)
const button = label => [...document.querySelectorAll('button')].find(node=>node.textContent===label)
try {
  const {default:App} = await server.ssrLoadModule('/src/app/App.tsx')
  await act(async()=>root.render(createElement(App,{key:'first'})))
  assert.ok(document.querySelector('[aria-label="Orbit onboarding"]'))
  assert.match(document.body.textContent,/Good to have you, Nidhish/)
  assert.equal(document.querySelector('[aria-label="Orbit assistant"]'),null,'New users must not enter or see the main assistant during onboarding')
  assert.equal(document.querySelector('[aria-label="Message Orbit"]'),null)
  assert.equal(micStarts,0,'Opening onboarding never starts the microphone')
  assert.match(document.body.textContent,/Chrome/)
  await act(async()=>button('Connect my apps').click())
  assert.equal(document.querySelectorAll('input[type=checkbox]').length,5)
  assert.equal(button('Connect Google account').disabled,true,'Host config cannot be invented by onboarding')
  await act(async()=>button('Talk with Orbit').click()); assert.equal(micStarts,1)
  await act(async()=>button('Set up later').click())
  assert.equal(document.querySelector('[aria-label="Orbit onboarding"]'),null)
  assert.ok(document.querySelector('[aria-label="Orbit assistant"]'))
  assert.ok(stops>0)
  await act(async()=>root.render(createElement(App,{key:'reload'})))
  assert.equal(document.querySelector('[aria-label="Orbit onboarding"]'),null,'A saved completion/defer survives a verified-account reload')
  await act(async()=>button('Settings').click())
  await act(async()=>button('Set up Orbit again').click())
  assert.ok(document.querySelector('[aria-label="Orbit onboarding"]'))
  for(let remaining=7; !button('Start using Orbit') && remaining>0; remaining--) await act(async()=>button('Skip for now').click())
  await act(async()=>button('Start using Orbit').click())
  assert.ok(document.querySelector('[aria-label="Orbit assistant"]'))
  console.log('ORBIT_ONBOARDING_CHECK success: actual App routing, welcome, integration choices, explicit voice, defer, resume, reopen, and finish passed in the isolated DOM.')
} finally {await act(async()=>root.unmount());await server.close();dom.window.close()}
