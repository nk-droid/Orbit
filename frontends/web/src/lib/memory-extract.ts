import { extractionSchema } from './firebase'
import { runHybrid } from './hybrid-task'
import { extractionPrompt, parseOperations, type ExtractionJob, type LearnedExtraction } from './memory'
/**
 * Runs automatic learning for one claimed conversation through the hybrid runner: Gemini Nano in Chrome when it's ready
 * and the job fits, otherwise the job's cloud model through Firebase AI Logic (App Check). JSON output.
 * The input is only the user's own words and the existing memories; the backend checks every result before saving,
 * whichever model produced it.
 */
export async function extractFacts(job: ExtractionJob): Promise<LearnedExtraction> {
  const result = await runHybrid<{ operations: unknown[] }>({
    task: 'memory_learning', prompt: extractionPrompt(job), instruction: job.instruction, cloudModel: job.model,
    schema: extractionSchema, validate: value => Array.isArray(value?.operations),
  })
  return { operations: parseOperations(JSON.stringify(result.value), job.limits.facts), inference: { source: result.source, model: result.model } }
}
