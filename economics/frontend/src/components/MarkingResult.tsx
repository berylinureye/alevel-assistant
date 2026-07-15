import type { AoJudgement, GradeConfidence, MarkingRun } from '../types'

interface MarkingResultProps {
  run: MarkingRun
}

const confidenceLabels: Record<GradeConfidence, string> = {
  high: '高',
  medium: '中',
  low: '低',
}

function AoEvidenceCard({ judgement }: { judgement: AoJudgement }) {
  return (
    <article className="ao-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold text-slate-950">{judgement.ao}</h3>
          {judgement.level ? <p className="mt-0.5 text-xs text-slate-500">{judgement.level}</p> : null}
        </div>
        {judgement.mark !== undefined ? (
          <p className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-sm font-semibold tabular-nums text-slate-900">
            {judgement.mark}{judgement.maxMark !== undefined ? ` / ${judgement.maxMark}` : ''}
          </p>
        ) : null}
      </div>

      <p className="mt-3 text-sm leading-6 text-slate-700">
        {judgement.rationale || '后端未返回分项理由，建议老师复核。'}
      </p>

      <div className="mt-4 grid gap-3 lg:grid-cols-2">
        <div>
          <p className="field-caption">学生原文证据</p>
          {judgement.studentEvidenceQuotes.length ? (
            <div className="mt-2 space-y-2">
              {judgement.studentEvidenceQuotes.map((quote) => (
                <blockquote key={quote} className="evidence-quote">“{quote}”</blockquote>
              ))}
            </div>
          ) : (
            <p className="mt-2 text-xs text-amber-700">缺少学生原文引证</p>
          )}
        </div>
        <div>
          <p className="field-caption">评分标准引用</p>
          {judgement.rubricReferences.length ? (
            <ul className="mt-2 space-y-1.5 text-xs leading-5 text-slate-600">
              {judgement.rubricReferences.map((reference) => (
                <li key={reference} className="flex gap-2">
                  <span className="text-indigo-600" aria-hidden="true">—</span>
                  <span>{reference}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-xs text-amber-700">缺少 Mark Scheme 引用</p>
          )}
        </div>
      </div>
    </article>
  )
}

function FeedbackColumn({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="feedback-column">
      <h3>{title}</h3>
      {items.length ? (
        <ul>
          {items.map((item) => <li key={item}>{item}</li>)}
        </ul>
      ) : (
        <p>本次结果未返回这一项。</p>
      )}
    </div>
  )
}

function reviewReasons(run: MarkingRun): string[] {
  const reasons: string[] = []
  const seen = new Set<string>()
  for (const rawReason of [...run.modelReview.issues, ...run.consistencyIssues]) {
    const reason = rawReason.trim()
    if (reason && !seen.has(reason)) {
      seen.add(reason)
      reasons.push(reason)
    }
  }
  return reasons
}

export function MarkingResult({ run }: MarkingResultProps) {
  const reasons = reviewReasons(run)
  return (
    <section className="result-card" role="region" aria-label="批改结果">
      <div className="panel-heading border-b border-slate-200">
        <span className="step-number" aria-hidden="true">03</span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="eyebrow">Evidence-first result</p>
              <h2 className="section-title">批改依据与建议</h2>
            </div>
            <span className={run.needsReview ? 'status-pill status-pill-warning' : 'status-pill status-pill-verified'}>
              {run.needsReview ? '需要老师复核' : '一致性检查通过'}
            </span>
          </div>
        </div>
      </div>

      <div className="space-y-7 p-4 sm:p-6">
        <section aria-labelledby="ao-evidence-heading">
          <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 id="ao-evidence-heading" className="text-lg font-semibold text-slate-950">AO 证据与判断</h2>
              <p className="mt-1 text-xs leading-5 text-slate-500">先核对学生原文与评分标准，再看总分。</p>
            </div>
            <span className="text-xs text-slate-400">Run {run.runId}</span>
          </div>
          {run.aoJudgements.length ? (
            <div className="grid gap-3 xl:grid-cols-2">
              {run.aoJudgements.map((judgement) => (
                <AoEvidenceCard key={judgement.ao} judgement={judgement} />
              ))}
            </div>
          ) : (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800" role="status">
              后端未返回 AO 分项证据；这个结果必须由老师复核。
            </div>
          )}
        </section>

        {run.needsReview ? (
          <section
            className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 sm:p-5"
            aria-labelledby="teacher-review-reasons-heading"
          >
            <p className="eyebrow text-amber-800">Consistency review</p>
            <h2
              id="teacher-review-reasons-heading"
              className="mt-1 text-lg font-semibold text-amber-950"
            >
              老师复核原因
            </h2>
            {reasons.length ? (
              <ul className="mt-3 space-y-2 text-sm leading-6 text-amber-950">
                {reasons.map((reason) => (
                  <li key={reason} className="flex gap-2">
                    <span className="text-amber-600" aria-hidden="true">•</span>
                    <span>{reason}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-sm leading-6 text-amber-900">
                后端未返回具体复核原因，请老师检查题源、证据与分数一致性。
              </p>
            )}
          </section>
        ) : null}

        <section className="score-panel" aria-labelledby="recommended-score-heading">
          <div>
            <p className="eyebrow text-indigo-700">Model recommendation</p>
            <h2 id="recommended-score-heading" className="mt-1 text-lg font-semibold text-slate-950">AI 建议分</h2>
            <p className="mt-2 text-xs leading-5 text-slate-500">不是最终成绩；老师复核记录为权威结论。</p>
          </div>
          <div className="sm:text-right">
            <p className="text-3xl font-semibold tracking-tight tabular-nums text-slate-950">
              {run.awardedMark} / {run.maxMark}
            </p>
            <div className="mt-2 flex flex-wrap gap-2 sm:justify-end">
              <span className="status-pill status-pill-neutral">{run.overallLevel}</span>
              <span className="status-pill status-pill-neutral">判分置信度：{confidenceLabels[run.confidence]}</span>
            </div>
          </div>
        </section>

        <div className="grid gap-3 lg:grid-cols-3">
          <FeedbackColumn title="做得好的地方" items={run.strengths} />
          <FeedbackColumn title="限制得分的因素" items={run.limitingFactors} />
          <FeedbackColumn title="下一步改进" items={run.improvementActions} />
        </div>

        <details className="source-details">
          <summary>查看本次批改 provenance</summary>
          <pre className="mt-3 max-h-64 overflow-auto border-t border-slate-200 pt-3 text-[11px] leading-5 text-slate-600">
            {JSON.stringify(run.provenance, null, 2)}
          </pre>
        </details>
      </div>
    </section>
  )
}
