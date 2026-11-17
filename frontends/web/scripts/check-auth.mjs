import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { createServer } from 'vite'
import { applyActionCode, confirmPasswordReset, deleteUser, reload } from 'firebase/auth'
process.env.VITE_FIREBASE_AUTH_EMULATOR_URL = 'http://127.0.0.1:9099'
const server = await createServer({ server: { middlewareMode: true }, logLevel: 'error' })
try {
  const account = await server.ssrLoadModule('/src/lib/account.ts')
  assert.equal(account.accountAuth.emulatorConfig?.host, '127.0.0.1', 'Refusing to test against production Auth')
  const email = `orbit-web-${randomUUID()}@example.invalid`
  const password = `${randomUUID()}aA1!`
  const nextPassword = `${randomUUID()}bB2!`
  const project = account.firebaseApp.options.projectId
  const getCode = async type => {
    const result = await (await fetch(`http://127.0.0.1:9099/emulator/v1/projects/${project}/oobCodes`)).json()
    return result.oobCodes.findLast(code => code.email === email && code.requestType === type).oobCode
  }
  assert.equal(await account.createAccount(email, password, 'Orbit Web Check'), true)
  const uid = account.accountAuth.currentUser.uid
  assert.equal(account.accountAuth.currentUser.emailVerified, false)
  assert.equal(account.accountAuth.currentUser.displayName, 'Orbit Web Check')
  await applyActionCode(account.accountAuth, await getCode('VERIFY_EMAIL'))
  await reload(account.accountAuth.currentUser)
  await account.accountAuth.currentUser.getIdToken(true)
  assert.equal(account.accountAuth.currentUser.emailVerified, true)
  await account.signOutAccount()
  assert.equal(account.accountAuth.currentUser, null)
  await assert.rejects(account.signInAccount(email, 'incorrect-password'))
  await account.signInAccount(email, password)
  assert.equal(account.accountAuth.currentUser.uid, uid)
  await account.resetPassword(email)
  await confirmPasswordReset(account.accountAuth, await getCode('PASSWORD_RESET'), nextPassword)
  await account.signOutAccount()
  await account.signInAccount(email, nextPassword)
  assert.equal(account.accountAuth.currentUser.uid, uid)
  assert.equal(account.accountAuth.currentUser.emailVerified, true)
  await deleteUser(account.accountAuth.currentUser)
  await account.signOutAccount()
  console.log('ORBIT_WEB_AUTH_CHECK success: signup, verification, wrong-password rejection, reset, signin, and signout passed.')
} catch (error) {
  console.error(`ORBIT_WEB_AUTH_CHECK failure: ${error.code || error.name || "unknown error"}`)
  process.exitCode = 1
} finally {
  await server.close()
}
