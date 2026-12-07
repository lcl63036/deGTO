export function fmt(n) {
  return Number(n || 0).toLocaleString('en-US')
}

export function mmss(sec) {
  if (sec === null || sec === undefined) return '--:--'
  const s = Math.max(0, Math.floor(sec))
  const m = Math.floor(s / 60)
  return `${String(m).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}
