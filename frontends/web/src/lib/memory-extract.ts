import config from './firebase-config.json'
import { createExtractionModel } from './firebase'
import { extractionPrompt, parseOperations, type ExtractionJob, type LearnedOperation } from './memory'

/**
 * Runs automatic learning for one claimed conversation: a text model through Firebase AI Logic (App Check), JSON output.
 * The input is only the user's own words and the existing memories; the backend checks every result before saving.
 */
export async function extractFacts(job: ExtractionJob): Promise<LearnedOperation[]> {
  const model = createExtractionModel(config, {
    debugToken: import.meta.env.DEV ? import.meta.env.VITE_FIREBASE_APPCHECK_DEBUG_TOKEN : undefined,
    siteKey: import.meta.env.VITE_FIREBASE_RECAPTCHA_ENTERPRISE_SITE_KEY,
  }, job.model, job.instruction)
  const result = await model.generateContent(extractionPrompt(job))
  return parseOperations(result.response.text(), job.limits.facts)
}
