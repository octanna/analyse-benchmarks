// Headless players for the plugin benchmark.
//
// node bots.js <host> <port> <target> <durationSec> <seed> [workers]
//
// Keeps about <target> players online for <durationSec>. Every bot walks a
// seeded random path around spawn, chats now and then, and leaves after a
// random session, then comes back (usually as the same player, sometimes as
// a brand new one). The same seed gives the same schedule on every run.
'use strict'

const { fork } = require('child_process')
const fs = require('fs')

const SESSION_MIN_S = Number(process.env.BOT_SESSION_MIN_S || 120)
const SESSION_MAX_S = Number(process.env.BOT_SESSION_MAX_S || 480)
const AWAY_MIN_S = Number(process.env.BOT_AWAY_MIN_S || 5)
const AWAY_MAX_S = Number(process.env.BOT_AWAY_MAX_S || 20)
const RETURN_RATE = Number(process.env.BOT_RETURN_RATE || 0.7)
const JOIN_RATE = Number(process.env.BOT_JOIN_PER_SEC || 4)
const ROAM_RADIUS = Number(process.env.BOT_ROAM_RADIUS || 40)
const VERSION = process.env.MC_VERSION || '1.21.11'

function rng (seed) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6D2B79F5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

if (process.argv[2] === '--worker') {
  worker(JSON.parse(process.argv[3]))
} else {
  coordinator()
}

function coordinator () {
  const [host, port, target, duration, seed, workersArg] = process.argv.slice(2)
  const total = Number(target)
  const workers = Math.max(1, Math.min(Number(workersArg || Math.ceil(total / 50)), total))
  const stats = { joins: 0, quits: 0, errors: 0, kicks: {}, online: 0 }
  const perWorker = new Map()
  const children = []
  const startedAt = Date.now()
  for (let w = 0; w < workers; w++) {
    const slots = []
    for (let i = w; i < total; i += workers) slots.push(i)
    const child = fork(__filename, ['--worker', JSON.stringify({
      host, port: Number(port), slots, total, duration: Number(duration), seed: Number(seed), startedAt
    })])
    child.on('message', (m) => {
      if (m.type === 'stats') {
        perWorker.set(w, m.stats)
      }
    })
    children.push(child)
  }
  const report = () => {
    const agg = { joins: 0, quits: 0, errors: 0, online: 0, kicks: {} }
    for (const s of perWorker.values()) {
      agg.joins += s.joins; agg.quits += s.quits; agg.errors += s.errors; agg.online += s.online
      for (const [k, v] of Object.entries(s.kicks)) agg.kicks[k] = (agg.kicks[k] || 0) + v
    }
    Object.assign(stats, agg)
    console.log(`[bots] t=${Math.round((Date.now() - startedAt) / 1000)}s online=${agg.online}/${total} joins=${agg.joins} quits=${agg.quits} errors=${agg.errors}`)
    if (process.env.BOT_STATS_FILE) fs.writeFileSync(process.env.BOT_STATS_FILE, JSON.stringify(agg, null, 2))
  }
  const timer = setInterval(report, 10000)
  let done = 0
  for (const c of children) {
    c.on('exit', () => {
      if (++done === children.length) {
        clearInterval(timer)
        report()
        process.exit(0)
      }
    })
  }
  const shutdown = () => { for (const c of children) c.send({ type: 'stop' }) }
  process.on('SIGTERM', shutdown)
  process.on('SIGINT', shutdown)
}

function worker (cfg) {
  const mineflayer = require('mineflayer')
  const stats = { joins: 0, quits: 0, errors: 0, online: 0, kicks: {} }
  const endAt = cfg.startedAt + cfg.duration * 1000
  let stopping = false
  const bots = new Set()
  const nameCounter = new Map()

  setInterval(() => process.send({ type: 'stats', stats }), 2000)
  process.on('message', (m) => { if (m.type === 'stop') stopAll() })

  function stopAll () {
    if (stopping) return
    stopping = true
    for (const b of bots) { try { b.quit('benchmark over') } catch (_) {} }
    setTimeout(() => process.exit(0), 3000)
  }
  setTimeout(stopAll, Math.max(0, endAt - Date.now()))

  for (const slot of cfg.slots) {
    const r = rng(cfg.seed * 100003 + slot)
    nameCounter.set(slot, 0)
    // Stagger the first joins at JOIN_RATE across all workers.
    const delay = (slot / JOIN_RATE) * 1000
    setTimeout(() => connect(slot, r, true), delay)
  }

  function nameFor (slot) {
    const gen = nameCounter.get(slot)
    return `b${String(slot).padStart(3, '0')}g${gen}`.slice(0, 16)
  }

  function connect (slot, r, first) {
    if (stopping) return
    if (!first && r() > RETURN_RATE) nameCounter.set(slot, nameCounter.get(slot) + 1)
    const bot = mineflayer.createBot({
      host: cfg.host,
      port: cfg.port,
      username: nameFor(slot),
      auth: 'offline',
      version: VERSION,
      hideErrors: true,
      checkTimeoutInterval: 60000,
      viewDistance: 'tiny'
    })
    bots.add(bot)
    let online = false
    let timers = []
    const clear = () => { for (const t of timers) clearTimeout(t); timers = [] }

    bot.once('spawn', () => {
      online = true
      stats.joins++
      stats.online++
      const sessionMs = (SESSION_MIN_S + r() * (SESSION_MAX_S - SESSION_MIN_S)) * 1000
      timers.push(setTimeout(() => { try { bot.quit('session over') } catch (_) {} }, sessionMs))
      const spawn = bot.entity.position.clone()
      const step = () => {
        if (!online) return
        const pos = bot.entity.position
        const dx = pos.x - spawn.x
        const dz = pos.z - spawn.z
        let yaw = r() * Math.PI * 2
        if (Math.hypot(dx, dz) > ROAM_RADIUS) yaw = Math.atan2(dx, dz) // head back towards spawn
        const idle = r() < 0.2
        bot.look(yaw, 0, true).catch(() => {})
        bot.setControlState('forward', !idle)
        bot.setControlState('jump', !idle && r() < 0.15)
        timers.push(setTimeout(step, 2000 + r() * 3000))
      }
      step()
      const chat = () => {
        if (!online) return
        try { bot.chat(`hello from ${bot.username} ${Math.floor(r() * 1000)}`) } catch (_) {}
        timers.push(setTimeout(chat, 45000 + r() * 75000))
      }
      timers.push(setTimeout(chat, 10000 + r() * 60000))
    })
    bot.on('kicked', (reason) => {
      const key = typeof reason === 'string' ? reason.slice(0, 80) : JSON.stringify(reason).slice(0, 80)
      stats.kicks[key] = (stats.kicks[key] || 0) + 1
    })
    bot.on('error', () => { stats.errors++ })
    bot.once('end', () => {
      clear()
      bots.delete(bot)
      if (online) { stats.online--; stats.quits++ }
      online = false
      bot.removeAllListeners()
      if (stopping) return
      const away = (AWAY_MIN_S + r() * (AWAY_MAX_S - AWAY_MIN_S)) * 1000
      setTimeout(() => connect(slot, r, false), away)
    })
  }
}
