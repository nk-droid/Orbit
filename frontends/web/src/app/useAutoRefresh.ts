import { useEffect, useRef } from 'react'
/** Refreshes when the card appears and when the app returns to the foreground. Replaces the old Refresh buttons. */
export function useAutoRefresh(refresh: () => unknown) {
  const latest = useRef(refresh); latest.current = refresh
  useEffect(() => {
    const again = () => { if (typeof document === 'undefined' || document.visibilityState !== 'hidden') void latest.current() }
    again()
    document.addEventListener('visibilitychange', again); window.addEventListener('focus', again)
    return () => { document.removeEventListener('visibilitychange', again); window.removeEventListener('focus', again) }
  }, [])
}
