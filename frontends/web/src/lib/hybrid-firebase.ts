import config from './firebase-config.json'
import { ensureAppCheck } from './firebase'

/** The Firebase app with App Check, for hybrid tasks' cloud requests. Same setup as the Live session and memory learning. */
export function hybridApp() {
  return ensureAppCheck(config, {
    debugToken: import.meta.env.DEV ? import.meta.env.VITE_FIREBASE_APPCHECK_DEBUG_TOKEN : undefined,
    siteKey: import.meta.env.VITE_FIREBASE_RECAPTCHA_ENTERPRISE_SITE_KEY,
  })
}
