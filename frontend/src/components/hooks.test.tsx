import { act, renderHook, waitFor } from '@testing-library/react'
import { expect, it } from 'vitest'

import { useLoad } from './hooks'

it('keeps the answer to the newest question when an older one arrives late', async () => {
  const answer: Record<string, (value: string) => void> = {}
  const { result, rerender } = renderHook(({ event }) => useLoad(() => new Promise<string>((done) => { answer[event] = done }), [event]),
    { initialProps: { event: 'old' } })
  rerender({ event: 'new' })
  await act(async () => answer.new('new event'))
  await waitFor(() => expect(result.current).toMatchObject({ data: 'new event', loading: false }))
  await act(async () => answer.old('old event'))
  expect(result.current.data).toBe('new event')
})
