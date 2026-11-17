import { getApp, getApps, initializeApp } from 'firebase/app'
import { connectAuthEmulator, createUserWithEmailAndPassword, getAuth, sendEmailVerification, sendPasswordResetEmail, signInWithEmailAndPassword, signOut, updateProfile } from 'firebase/auth'
import config from './firebase-config.json'

export const firebaseApp = getApps().length ? getApp() : initializeApp(config)
export const accountAuth = getAuth(firebaseApp)
if (import.meta.env.DEV && import.meta.env.VITE_FIREBASE_AUTH_EMULATOR_URL && !accountAuth.emulatorConfig) {
  connectAuthEmulator(accountAuth, import.meta.env.VITE_FIREBASE_AUTH_EMULATOR_URL)
}

export function accountError(error: unknown): string {
  const code = error && typeof error === 'object' && 'code' in error ? String(error.code) : ''
  switch (code) {
    case 'auth/email-already-in-use': return 'Unable to create this account. Try signing in or resetting your password.'
    case 'auth/invalid-email': return 'Enter a valid email address.'
    case 'auth/weak-password': case 'auth/password-does-not-meet-requirements': return 'Choose a stronger password with at least 8 characters.'
    case 'auth/invalid-credential': case 'auth/user-not-found': case 'auth/wrong-password': return 'The email or password is incorrect.'
    case 'auth/too-many-requests': return 'Too many attempts. Wait a little before trying again.'
    case 'auth/network-request-failed': return 'Could not connect. Check your internet connection and try again.'
    case 'auth/operation-not-allowed': return 'Email sign-in is not available right now. Please try again later.'
    default: return 'Could not complete that request. Please try again.'
  }
}

export async function createAccount(email: string, password: string, name: string) {
  const { user } = await createUserWithEmailAndPassword(accountAuth, email.trim(), password)
  if (name.trim()) await updateProfile(user, { displayName: name.trim().slice(0, 80) })
  // Account creation succeeds even if sending verification is temporarily unavailable.
  try { await sendEmailVerification(user); return true } catch { return false }
}
export async function signInAccount(email: string, password: string) {
  await signInWithEmailAndPassword(accountAuth, email.trim(), password)
}
export async function resetPassword(email: string) {
  try { await sendPasswordResetEmail(accountAuth, email.trim()) } catch (error) {
    const code = error && typeof error === 'object' && 'code' in error ? String(error.code) : ''
    if (code !== 'auth/user-not-found') throw error
  }
}
export function signOutAccount() { return signOut(accountAuth) }

export const onboardingKey = (uid: string) => `orbit:onboarding:v1:${uid}`
