import type { Judge } from './api'

/** Shows that Claude, not a string rule, made this call — and what rules alone would have said. */
export default function JudgeNote({ judge }: { judge: Judge }) {
  return (
    <div className="judge">
      <div className="judge-head">
        <span className="judge-chip">🧠 Claude judged</span>
        <b>{judge.verdict.replace('_', ' ')}</b>
        <span className={`rules-verdict ${judge.agrees ? 'agree' : 'disagree'}`}>
          rules alone: {judge.rules_verdict} {judge.agrees ? '✓ agrees' : '✗ would be wrong'}
        </span>
      </div>
      <div className="judge-reason">{judge.reasoning}</div>
    </div>
  )
}
