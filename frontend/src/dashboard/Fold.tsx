import { useState, type ReactNode } from 'react'

/** A section that stays folded until asked for. Its content mounts on the first opening and is then kept, so nothing inside
 * loads (or makes the server work) before someone wants it, and nothing is lost on closing. */
export function Fold({ title, hint, children, card = true }: { title: string; hint?: string; children: ReactNode; card?: boolean }) {
  const [seen, setSeen] = useState(false)
  const [open, setOpen] = useState(false)
  return (
    <details className={`fold${card ? ' card' : ''}`} open={open} onToggle={(e) => {
      if (e.target !== e.currentTarget) return // a fold inside this one
      setOpen(e.currentTarget.open)
      if (e.currentTarget.open) setSeen(true)
    }}>
      <summary onClick={(e) => { e.preventDefault(); setOpen(!open); setSeen(true) }}>
        <span className="fold-title">{title}</span>{hint && <span className="small muted">{hint}</span>}</summary>
      {seen && <div className="fold-body">{children}</div>}
    </details>
  )
}
