// Real model check using a generated fixture, never screen capture.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { AutoModelForVision2Seq, AutoProcessor, RawImage, env } from '@huggingface/transformers'
const config=JSON.parse(await readFile('../../shared/config/screen-awareness.json'))
env.cacheDir=resolve('../../.cache/screen-models/web')
env.allowLocalModels=false
console.log('Loading pinned browser-model assets into the local cache; no screen data is used.')
const processor=await AutoProcessor.from_pretrained(config.web.model,{revision:config.web.revision})
const model=await AutoModelForVision2Seq.from_pretrained(config.web.model,{revision:config.web.revision,device:'cpu',dtype:'q8'})
const image=await RawImage.read(resolve('../../.cache/screen-fixture.png'))
env.allowRemoteModels=false
const originalFetch=globalThis.fetch
globalThis.fetch=async()=>{throw Error('Network access is disabled during this inference check.')}
try {
 const text=processor.apply_chat_template([{role:'user',content:[{type:'image'},{type:'text',text:'Read the Status and Total in this synthetic test image.'}]}],{add_generation_prompt:true})
 const inputs=await processor(text,image)
 const output=await model.generate({...inputs,max_new_tokens:100,do_sample:false})
 const continuation=output.slice(null,[inputs.input_ids.dims.at(-1),null])
 const answer=processor.batch_decode(continuation,{skip_special_tokens:true})[0]
 console.log('Synthetic local-model answer:',answer)
 assert.ok(answer.trim().length>0)
 assert.ok(/42/.test(answer),'The local model should read the synthetic total')
 console.log('PASS: the actual web model analyzed a synthetic image locally with fetch blocked during inference.')
} finally {globalThis.fetch=originalFetch;await model.dispose()}
