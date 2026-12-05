import DeadlineRow from '../components/DeadlineRow'
import { useApp } from '../state/appContext'

export default function DeadlinesView() {
  const { deadlines, navigate } = useApp()

  return (
    <>
      <div className="block-head flush">
        <h2>Upcoming tests &amp; deadlines</h2>
        <button className="pill black" type="button" onClick={() => navigate('calendar')}>
          + Add from calendar
        </button>
      </div>
      <div className="tasks-col">
        {deadlines.map((d) => (
          <DeadlineRow key={d.id} deadline={d} />
        ))}
        {deadlines.length === 0 && <div className="card empty">No deadlines 🎉</div>}
      </div>
    </>
  )
}
