// Real account UI and speech lifecycle with isolated Auth and speech services.
import assert from 'node:assert/strict'
import {createElement, act} from 'react'
import {JSDOM} from 'jsdom'
import {createServer} from 'vite'
const dom = new JSDOM('<!doctype html><div id="root"></div>',{url:'http://orbit.test'})
for(const key of ['window','document','HTMLElement','HTMLInputElement','Element','Node']) globalThis[key]=dom.window[key]
Object.defineProperty(globalThis,'navigator',{configurable:true,value:dom.window.navigator})
globalThis.IS_REACT_ACT_ENVIRONMENT=true
const utterances=[],recognitions=[],calls=[]
globalThis.SpeechSynthesisUtterance=class{constructor(text){this.text=text}}
window.speechSynthesis={cancel(){},getVoices:()=>[],speak(utterance){utterances.push(utterance.text)}}
window.SpeechRecognition=class{constructor(){recognitions.push(this)}start(){this.started=true}abort(){this.aborted=true}}
const fixture=globalThis.accountJourneyFixture={auth:{currentUser:null},listener:null,calls}
fixture.emit=user=>{fixture.auth.currentUser=user;fixture.listener(user)}
fixture.create=async(email,password,name)=>{calls.push({kind:'signup',email,password,name});fixture.emit({uid:'new-account',email,emailVerified:false,getIdToken:async()=>''});return true}
fixture.signin=async(email,password)=>{calls.push({kind:'signin',email,password});fixture.emit({uid:'returning-account',email,emailVerified:true,getIdToken:async()=>''})}
const {createRoot}=await import('react-dom/client')
const server=await createServer({configFile:false,ssr:{noExternal:['firebase','firebase/auth']},server:{middlewareMode:true,hmr:false,ws:false},optimizeDeps:{noDiscovery:true,include:[]},logLevel:'error',plugins:[{
 name:'account-journey-isolation',enforce:'pre',
 resolveId(id,importer){if(id==='firebase/auth')return '\0journey-auth';if(!importer?.endsWith('/AccountGate.tsx'))return;if(id==='../lib/account')return '\0journey-account'},
 load(id){
  if(id==='\0journey-auth')return 'export function onIdTokenChanged(auth,listener){globalThis.accountJourneyFixture.listener=listener;listener(auth.currentUser);return ()=>{}};export const reload=async user=>{user.emailVerified=true};export const sendEmailVerification=async()=>{}'
  if(id==='\0journey-account')return 'const f=globalThis.accountJourneyFixture;export const accountAuth=f.auth;export const accountError=()=>"Could not complete that request.";export const createAccount=(...args)=>f.create(...args);export const signInAccount=(...args)=>f.signin(...args);export const resetPassword=async email=>{f.calls.push({kind:"reset",email})};export const signOutAccount=async()=>f.emit(null)'
 }
}]})
const root=createRoot(document.getElementById('root'))
const button=label=>[...document.querySelectorAll('button')].find(node=>node.textContent===label)
const input=()=>document.querySelector('input')
const setValue=async(value)=>act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input(),value);input().dispatchEvent(new dom.window.Event('input',{bubbles:true}))})
const submit=async()=>act(async()=>document.querySelector('form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true})))
try{
 const {default:AccountGate}=await server.ssrLoadModule('/src/app/AccountGate.tsx')
 await act(async()=>root.render(createElement(AccountGate,{children:()=>createElement('div',{'data-verified':true},'Integration onboarding')})))
 assert.match(document.body.textContent,/Hello. I’m Orbit/)
 assert.equal(document.querySelectorAll('input').length,1);assert.equal(input().autocomplete,'name')
 assert.equal(recognitions.length,0,'Welcome never starts microphone capture')
 assert.equal(document.querySelector('input[type=password]'),null)
 await act(async()=>button('Use voice').click())
 await act(async()=>recognitions.at(-1).onresult({results:[[{transcript:'My name is Asha'}]]}))
 assert.equal(input().value,'Asha');await submit()
 assert.equal(input().type,'email');assert.equal(document.querySelectorAll('input').length,1)
 await setValue('invalid');await submit();assert.match(document.body.textContent,/Enter a valid email/);assert.equal(calls.length,0)
 await act(async()=>button('Use voice').click())
 await act(async()=>recognitions.at(-1).onresult({results:[[{transcript:'My email is asha at example dot invalid.'}]]}))
 assert.equal(input().value,'asha@example.invalid')
 await act(async()=>button('Use voice').click())
 const old=recognitions.at(-1),late=old.onresult
 await submit()
 assert.equal(input().type,'password');assert.equal(document.querySelectorAll('input').length,1)
 assert.equal(old.aborted,true);assert.equal(button('Use voice'),undefined,'Password cannot activate dictation')
 await act(async()=>late({results:[[{transcript:'late speech must be ignored'}]]}))
 assert.equal(input().value,'');assert.equal(document.body.textContent.includes('late speech must be ignored'),false)
 const secret='Synthetic-manual-password-123!'
 await setValue(secret);assert.ok(utterances.every(text=>!text.includes(secret)))
 await submit()
 assert.deepEqual(calls[0],{kind:'signup',name:'Asha',email:'asha@example.invalid',password:secret})
 assert.equal(document.querySelector('input[type=password]'),null);assert.equal(document.querySelector('[data-verified]'),null)
 assert.match(document.body.textContent,/Check your inbox/)
 await act(async()=>button('I’ve verified my email').click());assert.ok(document.querySelector('[data-verified]'))
 await act(async()=>fixture.emit(null))
 assert.equal(input().autocomplete,'name');assert.equal(input().value,'');assert.equal(document.body.textContent.includes('asha@example.invalid'),false,'Signing out clears identity drafts')
 await act(async()=>button('Already use Orbit? Sign in').click())
 assert.equal(input().type,'email');assert.equal(document.querySelector('input[autocomplete=name]'),null)
 await setValue('returning@example.invalid');await submit();assert.equal(input().type,'password')
 await setValue(secret);await submit();assert.equal(calls.at(-1).kind,'signin');assert.ok(document.querySelector('[data-verified]'))
 await act(async()=>fixture.emit(null));await act(async()=>button('Already use Orbit? Sign in').click());await act(async()=>button('Forgot password?').click())
 await setValue('reset@example.invalid');await submit();assert.equal(calls.at(-1).kind,'reset');assert.match(document.body.textContent,/If an account uses this email/)
 assert.equal(document.querySelector('input[type=password]'),null)
 console.log('ORBIT_ACCOUNT_JOURNEY_CHECK success: sequential identity fields, manual password, stale dictation cancellation, verified entry, identity clearing, signin, and reset passed with isolated services.')
}finally{await act(async()=>root.unmount());await server.close();dom.window.close()}
