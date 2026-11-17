import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { onIdTokenChanged, reload, sendEmailVerification, type User } from 'firebase/auth'
import { accountAuth, accountError, createAccount, onboardingKey, resetPassword, signInAccount, signOutAccount } from '../lib/account'
import { OrbitLogo } from '../components/OrbitOrb'
import { glassVariables } from '../styles/glass-theme'

function completed(uid: string) { try { return localStorage.getItem(onboardingKey(uid)) === '1' } catch { return false } }

export default function AccountGate({ children }: { children: (user: User) => ReactNode }) {
  const [snapshot, setSnapshot] = useState<{ ready: boolean; user: User | null }>({ ready: false, user: null })
  const [onboarded, setOnboarded] = useState(false)
  const [mode, setMode] = useState<'signin' | 'signup' | 'reset'>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [resendAt, setResendAt] = useState(0)
  useEffect(() => onIdTokenChanged(accountAuth, user => {
    setSnapshot({ ready: true, user })
    setOnboarded(user ? completed(user.uid) : false)
    setPassword('')
    setError('')
    setNotice('')
  }), [])
  const user = snapshot.user
  async function run(action: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('')
    try { await action() } catch (cause) { setError(accountError(cause)) } finally { setBusy(false) }
  }
  function changeMode(next: typeof mode) { setMode(next); setError(''); setNotice(''); setPassword('') }
  async function submit(event: FormEvent) {
    event.preventDefault()
    await run(async () => {
      if (mode === 'reset') {
        await resetPassword(email)
        setNotice('If an account uses this email, a password reset link is on its way. Check your inbox and spam folder.')
      } else if (mode === 'signup') {
        if (password.length < 8) { setError('Use at least 8 characters for your password.'); return }
        const sent = await createAccount(email, password, name)
        setResendAt(sent ? Date.now() + 60_000 : 0)
        setNotice(sent ? 'A verification link has been sent to your email.' : 'Account created. Use Resend verification email to request your link.')
      } else { await signInAccount(email, password) }
      setPassword('')
    })
  }
  if (snapshot.ready && user?.emailVerified && onboarded) return children(user)
  return <main className="account-shell glass-scene" style={glassVariables}>
    <div className="glass-landscape" aria-hidden="true"><span /><span /></div>
    <section className="account-card" aria-labelledby="account-title">
    <div className="brand"><OrbitLogo />orbit</div>
    {!snapshot.ready ? <p role="status">Restoring your session…</p> : user ? <>
      <p className="eyebrow">{user.emailVerified ? 'WELCOME TO ORBIT' : 'ONE MORE STEP'}</p>
      <h1 id="account-title">{user.emailVerified ? 'A little space for you.' : 'Verify your email.'}</h1>
      {!user.emailVerified ? <>
        <p>Open the verification link sent to <strong>{user.email}</strong>, then come back here.</p>
        <button className="account-primary" disabled={busy} onClick={() => void run(async () => {
          await reload(user); await user.getIdToken(true)
          setSnapshot({ ready: true, user: accountAuth.currentUser })
          if (!accountAuth.currentUser?.emailVerified) setNotice('Your email is not verified yet. Open the link in your inbox first.')
        })}>I’ve verified my email</button>
        <button className="account-link" disabled={busy} onClick={() => void run(async () => {
          if (Date.now() < resendAt) { setNotice('Please wait a minute before requesting another email.'); return }
          await sendEmailVerification(user); setResendAt(Date.now() + 60_000); setNotice('Verification email sent. Check your spam folder too.')
        })}>Resend verification email</button>
      </> : <>
        <p>Type or talk to Orbit, and hear a response in the moment.</p>
        <ul className="onboarding-list">
          <li>Typed requests and voice use Google’s Gemini models through Firebase AI Logic.</li>
          <li>Typing leaves your microphone off. Tap Orbit or the microphone to talk; tap again to stop.</li>
          <li>Orbit currently keeps conversations in memory. Raw audio and persistent conversation history are not saved. Reminders are saved separately to your Orbit account when synced.</li>
          <li>Connecting Google or Slack accounts is a separate step when those integrations are available.</li>
        </ul>
        <button className="account-primary" onClick={() => {
          try { localStorage.setItem(onboardingKey(user.uid), '1') } catch { /* Continue for this session when storage is unavailable. */ }
          setOnboarded(true)
        }}>Open Orbit</button>
      </>}
      <button className="account-link" disabled={busy} onClick={() => void run(signOutAccount)}>Sign out / use another account</button>
    </> : <>
      <p className="eyebrow">YOUR PERSONAL ASSISTANT</p>
      <h1 id="account-title">{mode === 'signup' ? 'Make room for Orbit.' : mode === 'reset' ? 'Reset your password.' : 'Welcome back.'}</h1>
      <p>{mode === 'signup' ? 'Create one Orbit account to use on your devices.' : mode === 'reset' ? 'Enter your email to request a reset link.' : 'Sign in to your Orbit account.'}</p>
      {mode !== 'reset' && <div className="account-switch" aria-label="Account action">
        <button type="button" aria-pressed={mode === 'signin'} disabled={busy} onClick={() => changeMode('signin')}>Sign in</button>
        <button type="button" aria-pressed={mode === 'signup'} disabled={busy} onClick={() => changeMode('signup')}>Create account</button>
      </div>}
      <form onSubmit={submit}>
        {mode === 'signup' && <label>Name <span>(optional)</span><input autoComplete="name" value={name} maxLength={80} onChange={e => setName(e.target.value)} disabled={busy} /></label>}
        <label>Email<input required type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} disabled={busy} /></label>
        {mode !== 'reset' && <label>Password<input required type="password" autoComplete={mode === 'signup' ? 'new-password' : 'current-password'} minLength={mode === 'signup' ? 8 : undefined} value={password} onChange={e => setPassword(e.target.value)} disabled={busy} />{mode === 'signup' && <small>Use at least 8 characters.</small>}</label>}
        <button className="account-primary" disabled={busy}>{busy ? 'Please wait…' : mode === 'signup' ? 'Create account' : mode === 'reset' ? 'Send reset link' : 'Sign in'}</button>
      </form>
      {mode === 'signin' && <button className="account-link" disabled={busy} onClick={() => changeMode('reset')}>Forgot password?</button>}
      <button className="account-link" disabled={busy} onClick={() => changeMode(mode === 'signin' ? 'signup' : 'signin')}>{mode === 'signin' ? 'New to Orbit? Create an account' : 'Already have an account? Sign in'}</button>
    </>}
    {error && <p className="voice-error" role="alert">{error}</p>}
    {notice && <p className="account-notice" role="status">{notice}</p>}
  </section></main>
}
