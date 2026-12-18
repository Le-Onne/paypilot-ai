import type { LogLine } from '../api/types'
import { formatTime, humanize } from '../lib/format'

interface Props {
  logs: LogLine[]
  cited?: Set<number>
  focus?: number | null
}

/** The transaction's processing log, in order. Lines the report cites are highlighted. */
export function LogTimeline({ logs, cited, focus }: Props) {
  if (logs.length === 0) return <p className="muted card-body">No log lines for this transaction.</p>
  return (
    <ol className="timeline">
      {logs.map((line) => {
        const classes = [cited?.has(line.sequence) ? 'cited' : '', focus === line.sequence ? 'focus' : ''].join(' ')
        return (
          <li key={line.sequence} id={`log-${line.sequence}`} className={classes}>
            <span className="seq">{line.sequence}</span>
            <span className="time">{formatTime(line.logged_at)}</span>
            <span className="component">{humanize(line.component)}</span>
            <span>
              <span className={`level-${line.level}`}>{line.level === 'INFO' ? '' : `${line.level} `}</span>
              {line.message} <span className="event">{line.event}</span>
            </span>
          </li>
        )
      })}
    </ol>
  )
}
