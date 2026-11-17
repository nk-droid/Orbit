import assert from 'node:assert/strict'
import { createServer } from 'vite'
const contexts=[]
class AudioContext {
 state='suspended'; currentTime=0; destination={}; sources=[]
 constructor(options) { this.sampleRate=options.sampleRate; contexts.push(this) }
 async resume() { this.state='running'; this.onstatechange?.() }
 async close() { this.state='closed'; this.onstatechange?.() }
 createBuffer(_channels,count,rate) { const samples=new Float32Array(count); return {duration:count/rate,getChannelData:()=>samples,samples} }
 createBufferSource() { const source={connect(){},disconnect(){},start(when){this.when=when},stop(){this.stopped=true;this.onended?.()}}; this.sources.push(source); return source }
}
globalThis.AudioContext=AudioContext
Object.defineProperty(globalThis,'navigator',{configurable:true,value:{mediaDevices:{getUserMedia:()=>{throw Error('Playback must never start capture')}}}})
const server=await createServer({configFile:false,server:{middlewareMode:true,hmr:false,ws:false},optimizeDeps:{noDiscovery:true,include:[]},logLevel:'error'})
try {
 const {LiveAudio}=await server.ssrLoadModule('/src/lib/live-audio.ts')
 const errors=[], audio=new LiveAudio(error=>errors.push(error)); await audio.prepare()
 const pcm=Buffer.from(new Int16Array(2400).fill(16384).buffer).toString('base64')
 const context=contexts[0]
 audio.play(pcm); assert.equal(context.sources[0].when,.16); assert.equal(audio.playing,true,'Queued pre-roll is part of playback')
 context.currentTime=.15; audio.play(pcm)
 assert.equal(context.sources[1].when,.26,'A jittery arrival does not insert a fresh delay into the audio timeline')
 context.currentTime=.29; audio.play(pcm)
 assert.equal(context.sources[2].when,.36,'Buffered chunks remain sample-contiguous')
 assert.equal(context.sources[0].buffer.samples[0],.5,'Little-endian PCM reaches the output unchanged')
 context.sources.forEach(source=>source.onended?.()); assert.equal(audio.playing,false)
 context.currentTime=.9; audio.play(pcm); assert.equal(context.sources[3].when,1.06,'A drained stream starts with pre-roll again')
 audio.interrupt(); assert.equal(audio.playing,false); assert.equal(context.sources[3].stopped,true)
 context.currentTime=1; audio.play(pcm); assert.equal(context.sources[4].when,1.16,'Interrupted audio cannot leak into the next turn')
 await audio.close(); assert.equal(audio.playing,false); assert.equal(contexts.length,1,'Speech output never creates a microphone graph'); assert.deepEqual(errors,[])
 // Exercise the actual microphone callback with isolated media adapters.
 const worklets=[]
 globalThis.AudioWorkletNode=class { port={}; constructor(){worklets.push(this)} connect(){} disconnect(){} }
 AudioContext.prototype.audioWorklet={addModule:async()=>{}}
 AudioContext.prototype.createGain=()=>({gain:{value:0},connect(){}})
 AudioContext.prototype.createMediaStreamSource=()=>({connect(){}})
 const track={stop(){this.stopped=true},addEventListener(){}}
 Object.defineProperty(globalThis,'navigator',{configurable:true,value:{mediaDevices:{getUserMedia:async()=>({getTracks:()=>[track],getAudioTracks:()=>[track]})}}})
 const protectedAudio=new LiveAudio(), frames=[]; await protectedAudio.prepare()
 const speaker=contexts.at(-1)
 await protectedAudio.enableMic(frame=>frames.push(Buffer.from(frame,'base64')))
 const mic=worklets.at(-1), speech=new Int16Array(640).fill(1234).buffer
 const input=()=>mic.port.onmessage({data:speech})
 input(); assert.equal(frames.at(-1).readInt16LE(0),1234,'User input reaches the model while listening')
 protectedAudio.play(pcm); input(); assert.ok(frames.at(-1).every(byte=>byte===0),'Speaker playback is never reflected back as a user utterance')
 speaker.currentTime=.26; speaker.sources.at(-1).onended(); speaker.currentTime=.3; input()
 assert.ok(frames.at(-1).every(byte=>byte===0),'The short room-echo tail remains protected')
 speaker.currentTime=.6; input(); assert.equal(frames.at(-1).readInt16LE(0),1234,'Listening resumes after playback and the echo tail')
 protectedAudio.play(pcm); protectedAudio.protectReplies=false; input()
 assert.equal(frames.at(-1).readInt16LE(0),1234,'The explicit voice-interruption option restores talk-over input')
 protectedAudio.protectReplies=true; input(); assert.ok(frames.at(-1).every(byte=>byte===0))
 const beforeClose=frames.length; await protectedAudio.close(); input(); assert.equal(frames.length,beforeClose); assert.equal(track.stopped,true)
 console.log('ORBIT_AUDIO_BUFFER_CHECK success: bounded pre-roll, contiguous jittery packets, PCM fidelity, drain/rebuffer, interruption cleanup, no implicit capture, speaker echo suppression, tail recovery, explicit talk-over, and stop cleanup passed.')
} finally { await server.close() }
