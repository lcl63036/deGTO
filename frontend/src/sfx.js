// 轻量音效：用 Web Audio 合成，无需音频资源文件（柔和音色，低音量）
let ctx = null

function audio() {
  if (typeof window === 'undefined') return null
  const Ctx = window.AudioContext || window.webkitAudioContext
  if (!Ctx) return null
  if (!ctx) ctx = new Ctx()
  if (ctx.state === 'suspended') ctx.resume()
  return ctx
}

function tone(c, { from, to = from, dur, type = 'sine', gain = 0.05, delay = 0 }) {
  const t0 = c.currentTime + delay
  const osc = c.createOscillator()
  const g = c.createGain()
  osc.type = type
  osc.frequency.setValueAtTime(from, t0)
  if (to !== from) osc.frequency.exponentialRampToValueAtTime(to, t0 + dur)
  g.gain.setValueAtTime(0.0001, t0)
  g.gain.linearRampToValueAtTime(gain, t0 + 0.012)
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur)
  osc.connect(g).connect(c.destination)
  osc.start(t0)
  osc.stop(t0 + dur + 0.02)
}

export function sfx(kind) {
  const c = audio()
  if (!c) return
  if (kind === 'deal') {
    // 发牌：哒、哒 两下轻快的牌面摩擦声
    tone(c, { from: 1400, to: 900, dur: 0.045, type: 'triangle', gain: 0.05 })
    tone(c, { from: 1400, to: 900, dur: 0.045, type: 'triangle', gain: 0.045, delay: 0.13 })
  } else if (kind === 'check') {
    // 过牌：指节敲桌子的低沉木质声
    tone(c, { from: 220, to: 170, dur: 0.07, gain: 0.09 })
    tone(c, { from: 210, to: 160, dur: 0.08, gain: 0.06, delay: 0.1 })
  } else if (kind === 'fold') {
    // 弃牌：柔和下滑
    tone(c, { from: 420, to: 250, dur: 0.18, gain: 0.045 })
  } else if (kind === 'bet') {
    // 下注：金币爆开的清脆金属声
    tone(c, { from: 1760, dur: 0.05, type: 'triangle', gain: 0.045 })
    tone(c, { from: 2093, dur: 0.05, type: 'triangle', gain: 0.04, delay: 0.03 })
    tone(c, { from: 2637, dur: 0.06, type: 'triangle', gain: 0.032, delay: 0.06 })
    tone(c, { from: 880, dur: 0.09, gain: 0.035, delay: 0.02 })
  } else if (kind === 'allin') {
    // 全下：温暖的上行琶音
    tone(c, { from: 523, dur: 0.1, gain: 0.05 })
    tone(c, { from: 659, dur: 0.1, gain: 0.045, delay: 0.08 })
    tone(c, { from: 784, dur: 0.18, gain: 0.04, delay: 0.16 })
  } else if (kind === 'win') {
    // 收池：上扬的喝彩和弦
    tone(c, { from: 523, dur: 0.22, gain: 0.04 })
    tone(c, { from: 659, dur: 0.22, gain: 0.036, delay: 0.02 })
    tone(c, { from: 784, dur: 0.26, gain: 0.034, delay: 0.04 })
    tone(c, { from: 1047, dur: 0.42, gain: 0.032, delay: 0.16 })
    tone(c, { from: 1318, dur: 0.36, gain: 0.022, delay: 0.24 })
    tone(c, { from: 262, dur: 0.5, gain: 0.02 })
  } else if (kind === 'chat') {
    // 聊天气泡弹出：轻柔上滑 + 尾音
    tone(c, { from: 300, to: 900, dur: 0.25, gain: 0.045 })
    tone(c, { from: 1200, to: 1500, dur: 0.2, gain: 0.028, delay: 0.15 })
  } else if (kind === 'bonus') {
    // 娱乐模式额外奖励：华丽的上行琶音
    const notes = [523, 659, 784, 1047, 1318]
    notes.forEach((f, i) => {
      tone(c, { from: f, dur: 0.16, gain: 0.045 - i * 0.004, delay: i * 0.075 })
    })
    tone(c, { from: 1568, dur: 0.5, gain: 0.03, delay: 0.42 })
  }
}
