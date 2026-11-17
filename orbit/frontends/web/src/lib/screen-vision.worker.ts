/// <reference lib="webworker" />
import { AutoProcessor, AutoModelForVision2Seq, RawImage, env } from '@huggingface/transformers'
import config from '../../../../shared/config/screen-awareness.json'

// Model assets are fetched before capture. No inference API, telemetry, or image upload exists.
env.allowLocalModels = false
env.useBrowserCache = true
if (env.backends.onnx.wasm) env.backends.onnx.wasm.numThreads = 1
let model: any = null, processor: any = null
let busy = false
self.onmessage = async ({ data }) => {
  if (busy) { self.postMessage({ id: data.id, error: 'Local model is busy.' }); return }
  busy = true
  try {
    if (data.type === 'load') {
      if (!model) {
        env.allowRemoteModels = true
        processor = await AutoProcessor.from_pretrained(config.web.model, { revision: config.web.revision })
        // Quantized CPU/WASM also works when WebGPU is unavailable. No cloud fallback.
        model = await AutoModelForVision2Seq.from_pretrained(config.web.model, {
          revision: config.web.revision, device: 'wasm', dtype: 'q8',
          progress_callback: (event: any) => { if (event.status === 'progress') self.postMessage({ progress: Math.round(event.progress ?? 0) }) },
        })
        env.allowRemoteModels = false
      }
      self.postMessage({ id: data.id, ready: true })
    } else if (data.type === 'infer') {
      if (!model || !processor) throw Error('Local model is not loaded.')
      if (!(data.pixels instanceof ArrayBuffer) || data.width <= 0 || data.height <= 0 || data.width * data.height > config.maxImageDimension ** 2 || data.pixels.byteLength !== data.width * data.height * 4 || typeof data.question !== 'string' || data.question.length > 1000) throw Error('Invalid local frame.')
      const image = new RawImage(new Uint8ClampedArray(data.pixels), data.width, data.height, 4)
      const messages = [{ role: 'user', content: [{ type: 'image' }, { type: 'text', text: config.defaultQuestion + '\nQuestion: ' + data.question }] }]
      const prompt = processor.apply_chat_template(messages, { add_generation_prompt: true })
      const inputs = await processor(prompt, image)
      const output = await model.generate({ ...inputs, max_new_tokens: config.maxOutputTokens, do_sample: false })
      const continuation = output.slice(null, [inputs.input_ids.dims.at(-1), null])
      const answer = processor.batch_decode(continuation, { skip_special_tokens: true })[0]
      self.postMessage({ id: data.id, answer: String(answer).trim().slice(0, 6000) })
      for (const value of Object.values(inputs)) if (value && typeof (value as any).dispose === 'function') (value as any).dispose()
      output.dispose?.()
    } else throw Error('Unsupported local-model operation.')
  } catch { self.postMessage({ id: data.id, error: data.type === 'load' ? 'The local model could not load. Check storage, memory, and model download access.' : 'The local model could not analyze this frame. Try a smaller source or another screenshot.' }) }
  finally { busy = false }
}
