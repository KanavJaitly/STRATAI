import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useAuth } from './authState'

/** Signs out and goes to the login page; if the server cannot be reached, says that you are still signed in. */
export function SignOutButton({ className }: { className?: string }) {
  const { signOut } = useAuth()
  const navigate = useNavigate()
  const [failed, setFailed] = useState(false)
  const leave = async () => {
    setFailed(false)
    try {
      await signOut()
    } catch {
      setFailed(true)
      return
    }
    navigate('/auth/login', { replace: true })
  }
  return (
    <>
      <button type="button" className={className} onClick={() => void leave()}>Log out</button>
      {failed && <span className="small" role="alert"> Could not reach StratAI, so you are still signed in. Try again.</span>}
    </>
  )
}
