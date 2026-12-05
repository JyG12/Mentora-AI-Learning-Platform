// The Focus page: how much the student has studied with the focus timer, and
// the mascot those blocks have grown. Everything comes from /api/focus
// (lib/focus.ts), held in the app state so Home's mascot grows with it.
import { useEffect } from 'react'
import GrowingMascot from '../components/GrowingMascot'
import { coinsFor, GIVE_UP_XP } from '../lib/focus'
import { minutesLabel } from '../lib/focusTimer'
import { useApp } from '../state/appContext'
import './FocusView.css'

const DOW = ['S', 'M', 'T', 'W', 'T', 'F', 'S']

export default function FocusView() {
  const { user, focusStats: stats, refreshFocus, classrooms, timerOn, timerIdle, timerLabel, toggleTimer, focusMinutes, navigate } =
    useApp()

  // Fresh on every visit: another device may have added a block.
  useEffect(() => {
    void refreshFocus()
  }, [refreshFocus])

  const growth = stats?.mascot ?? null
  const span = growth ? growth.next_level_xp - growth.level_xp : 1
  const into = growth ? growth.xp - growth.level_xp : 0
  const maxDay = Math.max(1, ...(stats?.days.map((d) => d.minutes) ?? [0]))
  const colorOf = (moduleId: string | null) => classrooms.find((c) => c.moduleId === moduleId)?.color ?? '#cfcdc2'
  const weekTotal = Math.max(1, stats?.week_minutes ?? 0)

  return (
    <section className={`focus-page${stats ? '' : ' loading'}`}>
      <div className="card focus-hero">
        <GrowingMascot value={user.mascot} box={128 + Math.min(10, (growth?.level ?? 1) - 1) * 4} growth={growth} scene showLevel />
        <div className="focus-hero-text">
          <h2>Level {growth?.level ?? 1}</h2>
          <div className="xp-bar" role="progressbar" aria-valuemin={0} aria-valuemax={span} aria-valuenow={into}>
            <span style={{ width: `${Math.min(100, (into / span) * 100)}%` }} />
          </div>
          <p className="mut">
            {growth ? `${into} / ${span} XP · ${span - into} XP to level ${growth.level + 1}` : 'Loading…'}
          </p>
          <p className="mut tiny">
            A finished {minutesLabel(focusMinutes)} block earns {focusMinutes} XP and {coinsFor(focusMinutes)} coins.
            Giving up earns nothing and costs {GIVE_UP_XP} XP.
          </p>
          {growth?.sleepy && (
            <p className="focus-sleepy">Your mascot is sleepy after a block was given up — finish one to wake it up.</p>
          )}
          <button className="pill black" type="button" onClick={toggleTimer}>
            {timerOn ? `Pause · ${timerLabel}` : timerIdle ? `Start a ${minutesLabel(focusMinutes)} block` : `Resume · ${timerLabel}`}
          </button>
        </div>
      </div>

      <div className="focus-stats">
        <div className="focus-stat">
          <div className="n">{minutesLabel(stats?.today_minutes ?? 0)}</div>
          <div className="l">Today · {stats?.completed_today ?? 0} finished</div>
        </div>
        <div className="focus-stat">
          <div className="n">{minutesLabel(stats?.week_minutes ?? 0)}</div>
          <div className="l">This week</div>
        </div>
        <div className="focus-stat">
          <div className="n">{minutesLabel(stats?.total_minutes ?? 0)}</div>
          <div className="l">All time</div>
        </div>
      </div>

      <div className="focus-grid">
        <div className="card">
          <h4>Last 14 days</h4>
          <div className="focus-bars">
            {(stats?.days ?? []).map((d, i, all) => (
              <div key={d.date} className={`focus-bar${i === all.length - 1 ? ' today' : ''}`} title={`${d.date}: ${minutesLabel(d.minutes)}`}>
                <span className="fill" style={{ height: `${(d.minutes / maxDay) * 100}%` }} />
                <span className="day">{DOW[new Date(`${d.date}T00:00:00`).getDay()]}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <h4>This week by module</h4>
          {stats?.modules.length ? (
            <div className="focus-modules">
              {stats.modules.map((m) => (
                <div key={m.module_id ?? 'none'} className="focus-module">
                  <span className="name">{m.module_code || 'General study'}</span>
                  <span className="track">
                    <span style={{ width: `${(m.minutes / weekTotal) * 100}%`, background: colorOf(m.module_id) }} />
                  </span>
                  <span className="mins">{minutesLabel(m.minutes)}</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="mut">No focus blocks this week yet. Pick a module in the timer to see it here.</p>
          )}
        </div>

        <div className="card focus-shop">
          <h4>Coins</h4>
          <div className="focus-coins">
            🪙 <strong>{stats?.coins.balance ?? 0}</strong>
          </div>
          <p className="mut tiny">
            {stats ? `${stats.coins.earned} earned from finished blocks · ${stats.coins.spent} spent` : ' '}
          </p>
          <p className="mut">Spend them on hats, scarves, backgrounds and colours for your mascot.</p>
          <button className="pill yellow" type="button" onClick={() => navigate('shop')}>
            Open the shop →
          </button>
        </div>
      </div>
    </section>
  )
}
