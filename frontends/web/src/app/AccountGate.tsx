import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { onIdTokenChanged, reload, sendEmailVerification, type User } from 'firebase/auth'
import { accountAuth, accountError, createAccount, resetPassword, signInAccount, signOutAccount } from '../lib/account'
import { AccountVoice } from '../lib/account-voice'
import { CloudPromptVoice } from '../lib/prompt-voice'
import journey from '../../../../shared/config/account-journey.json'
import WelcomePresence from './WelcomePresence'
import { glassVariables } from '../styles/glass-theme'

export default function AccountGate({ children }: { children: (user: User) => ReactNode }) {
  const [snapshot, setSnapshot] = useState<{ ready: boolean; user: User | null }>({ ready: false, user: null })
  const [mode, setMode] = useState<'signin' | 'signup' | 'reset'>('signup')
  const [step, setStep] = useState<'name' | 'email' | 'password'>('name')
  const [email, setEmail] = useState(''), [password, setPassword] = useState(''), [name, setName] = useState('')
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('')
  const [voiceNotice, setVoiceNotice] = useState(''), [resendAt, setResendAt] = useState(0)
  const [speaking, setSpeaking] = useState(false)
  const speech = useMemo(() => new AccountVoice(setVoiceNotice, new CloudPromptVoice(), setSpeaking), [])
  const previousUser = useRef<string | null>(null)
  const user = snapshot.user
  const prompt = step === 'name' ? journey.name : step === 'password' ? mode === 'signup' ? journey.password : journey.signinPassword : mode === 'reset' ? journey.reset : mode === 'signin' ? journey.signinEmail : journey.email
  useEffect(() => onIdTokenChanged(accountAuth, next => {
    if (!next && previousUser.current) { setName(''); setEmail(''); setMode('signup'); setStep('name') }
    previousUser.current = next?.uid ?? null
    speech.stop(); setSnapshot({ ready: true, user: next }); setPassword(''); setError(''); setNotice(''); setVoiceNotice('')
  }), [speech])
  useEffect(() => {
    speech.stop(); setVoiceNotice('')
    // Spoken text isn't repeated on screen; it stays available to screen readers.
    if (snapshot.ready && !user?.emailVerified) speech.speak(user ? journey.verify : step === 'name' ? `${journey.greeting} ${prompt}` : prompt)
    return () => speech.stop()
  }, [speech, snapshot.ready, user?.uid, prompt, step])
  useEffect(() => {
    const stop = () => speech.stop()
    const visibility = () => { if (document.hidden) stop() }
    window.addEventListener('pagehide', stop); document.addEventListener('visibilitychange', visibility)
    return () => { stop(); window.removeEventListener('pagehide', stop); document.removeEventListener('visibilitychange', visibility) }
  }, [speech])
  async function run(action: () => Promise<void>) {
    speech.stop(); setBusy(true); setError(''); setNotice(''); setVoiceNotice('')
    try { await action() } catch (cause) { setError(accountError(cause)) } finally { setBusy(false) }
  }
  function changeMode(next: typeof mode) {
    speech.stop(); setMode(next); setStep(next === 'signup' ? 'name' : 'email'); setError(''); setNotice(''); setPassword(''); setVoiceNotice('')
  }
  function back() {
    speech.stop(); setPassword(''); setError(''); setVoiceNotice(''); setStep(step === 'password' ? 'email' : 'name')
  }
  async function submit(event: FormEvent) {
    event.preventDefault(); speech.stop(); setError(''); setVoiceNotice('')
    if (step === 'name') { if (name.trim()) setStep('email'); return }
    if (step === 'email') {
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) { setError('Enter a valid email address.'); return }
      if (mode === 'reset') { await run(async () => { await resetPassword(email); setNotice('If an account uses this email, a reset link is on its way. Check your inbox and spam folder.') }); return }
      setStep('password'); return
    }
    const secret = password; setPassword('')
    await run(async () => {
      if (mode === 'signup') {
        if (secret.length < 8) { setError('Use at least 8 characters for your password.'); return }
        const sent = await createAccount(email, secret, name)
        setResendAt(sent ? Date.now() + 60_000 : 0)
        setNotice(sent ? 'A verification link has been sent to your email.' : 'Account created. Use Resend verification email to request your link.')
      } else await signInAccount(email, secret)
    })
  }
  if (snapshot.ready && user?.emailVerified) return children(user)
  const number = mode === 'signup' ? step === 'name' ? 1 : step === 'email' ? 2 : 3 : step === 'password' ? 2 : 1
  return <main className="account-shell account-journey welcome-split glass-scene" style={glassVariables} aria-label="Orbit account onboarding">
    <WelcomePresence phase={voiceNotice.startsWith('Listening') ? 'listening' : speaking ? 'speaking' : 'idle'} onOrbit={() => speech.speak(user ? journey.verify : prompt)}>
      {!user && snapshot.ready && step !== 'password' && <button className="quiet" disabled={busy} onClick={() => speech.listen(step, value => { if (step === 'name') setName(value); else setEmail(value) })}>Use voice</button>}
      {voiceNotice && step !== 'password' && <p role="status">{voiceNotice}</p>}
    </WelcomePresence>
    <section className="account-card" aria-labelledby="account-title">
      {!snapshot.ready ? <p role="status">Restoring your session…</p> : user ? <>
        <p className="eyebrow">ONE MORE STEP</p><h1 id="account-title">Check your inbox.</h1><p className="sr-only">{journey.verify}</p><p className="account-detail">{user.email}</p>
        <button className="account-primary primary" disabled={busy} onClick={() => void run(async () => { await reload(user); await user.getIdToken(true); setSnapshot({ready:true,user:accountAuth.currentUser}); if (!accountAuth.currentUser?.emailVerified) setNotice('Open the verification link in your inbox first, then try again.') })}>I’ve verified my email</button>
        <button className="account-link quiet" disabled={busy} onClick={() => void run(async () => { if (Date.now() < resendAt) { setNotice('Please wait a minute before requesting another email.'); return }; await sendEmailVerification(user); setResendAt(Date.now()+60_000); setNotice('Verification email sent. Check your spam folder too.') })}>Resend verification email</button>
        <button className="account-link destructive" disabled={busy} onClick={() => void run(signOutAccount)}>Sign out / use another account</button>
      </> : <>
        <p className="eyebrow">{mode === 'reset' ? 'RESET PASSWORD' : `${number} / ${mode === 'signup' ? 3 : 2}`}</p>
        <h1 id="account-title" className="sr-only" aria-live="polite">{step === 'name' && mode === 'signup' ? `${journey.greeting} ${prompt}` : prompt}</h1>
        <form onSubmit={event => { void submit(event) }}>
          {step === 'name' ? <label>Your name<input key="name" autoFocus autoComplete="name" maxLength={80} value={name} onChange={event => setName(event.target.value)} disabled={busy} required /></label> : step === 'email' ? <label>Email<input key="email" autoFocus type="email" autoComplete="email" value={email} onChange={event => setEmail(event.target.value)} disabled={busy} required /></label> : <>
            <p className="account-detail">{email.trim()} <button type="button" className="account-edit quiet" disabled={busy} onClick={back}>Edit email</button></p>
            <label>Password<input key={`${mode}-password`} autoFocus required type="password" autoComplete={mode === 'signup' ? 'new-password' : 'current-password'} minLength={mode === 'signup' ? 8 : undefined} value={password} onFocus={() => speech.stop()} onChange={event => setPassword(event.target.value)} disabled={busy} /></label>
            <small>Typed only. Your password stays out of voice and AI.</small>
          </>}
          <button className="account-primary primary" disabled={busy || (step === 'name' ? !name.trim() : step === 'email' ? !email.trim() : !password)}>{busy ? 'Please wait…' : step !== 'password' ? mode === 'reset' ? 'Send reset link' : 'Continue' : mode === 'signup' ? 'Create account' : 'Sign in'}</button>
        </form>
        <div className="account-secondary-actions">
        {step !== 'name' && mode === 'signup' && <button className="account-link quiet" disabled={busy} onClick={back}>Back</button>}
        {step === 'name' && <button className="account-link quiet" disabled={busy} onClick={() => { speech.stop(); setName(''); setStep('email') }}>Skip name</button>}
        {mode === 'signin' && <button className="account-link quiet" disabled={busy} onClick={() => changeMode('reset')}>Forgot password?</button>}
        <button className="account-link quiet" disabled={busy} onClick={() => changeMode(mode === 'signin' ? 'signup' : 'signin')}>{mode === 'signin' ? 'New to Orbit? Create an account' : 'Already use Orbit? Sign in'}</button>
        </div>
      </>}
      {error && <p className="voice-error" role="alert">{error}</p>}{notice && <p className="account-notice" role="status">{notice}</p>}
    </section>
  </main>
}
