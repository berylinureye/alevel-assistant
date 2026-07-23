import type { FormEvent } from 'react'
import { useState } from 'react'

import { ApiError } from '../api/client'
import type { TeacherReviewRecord, TeacherReviewRequest } from '../types'

interface TeacherReviewProps {
  maxMark?: number
  recommendedMark?: number
  submittedReview: TeacherReviewRecord | null
  restored: boolean
  onSubmit: (request: TeacherReviewRequest) => Promise<void>
}

export function TeacherReview({
  maxMark,
  recommendedMark,
  submittedReview,
  restored,
  onSubmit,
}: TeacherReviewProps) {
  const [teacherMark, setTeacherMark] = useState(
    recommendedMark === undefined ? '' : String(recommendedMark),
  )
  const [reason, setReason] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (submittedReview) {
    return (
      <section className="teacher-review-card" aria-labelledby="teacher-review-complete-title">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="eyebrow text-emerald-700">Append-only teacher review</p>
            <h2 id="teacher-review-complete-title" className="mt-1 text-lg font-semibold text-slate-950">
              老师复核为最终依据
            </h2>
          </div>
          <span className="status-pill status-pill-verified">已记录</span>
        </div>
        <p className="mt-4 text-xl font-semibold tabular-nums text-slate-950">
          老师最终分：{submittedReview.teacherMark}{maxMark !== undefined ? ` / ${maxMark}` : ''}
        </p>
        <p className="mt-2 text-sm leading-6 text-slate-700">{submittedReview.reason}</p>
        <p className="mt-4 border-t border-emerald-200 pt-3 text-xs text-slate-500">
          AI 原建议分：{recommendedMark ?? '—'}{maxMark !== undefined ? ` / ${maxMark}` : ''} · 原结果保持不变
        </p>
      </section>
    )
  }

  if (restored) {
    return (
      <section className="panel-card" aria-labelledby="teacher-review-restored-title">
        <div className="panel-heading">
          <span className="step-number" aria-hidden="true">04</span>
          <div>
            <p className="eyebrow">Historical result</p>
            <h2 id="teacher-review-restored-title" className="section-title">
              老师最终复核
            </h2>
            <p className="section-copy">
              这是恢复的历史结果。若要提交老师最终复核，请重新粘贴原 Essay 并重新批改，以完成原文身份校验。
            </p>
          </div>
        </div>
      </section>
    )
  }

  const parsedMark = Number(teacherMark)
  const markIsValid =
    teacherMark.trim() !== '' &&
    Number.isInteger(parsedMark) &&
    parsedMark >= 0 &&
    (maxMark === undefined || parsedMark <= maxMark)
  const canSubmit = markIsValid && reason.trim().length >= 10 && !submitting

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!canSubmit) return
    setSubmitting(true)
    setError(null)
    try {
      await onSubmit({ teacherMark: parsedMark, reason: reason.trim() })
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : '老师复核提交失败，请重试。')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="panel-card" aria-labelledby="teacher-review-title">
      <div className="panel-heading">
        <span className="step-number" aria-hidden="true">04</span>
        <div>
          <p className="eyebrow">Authoritative decision</p>
          <h2 id="teacher-review-title" className="section-title">老师最终复核</h2>
          <p className="section-copy">复核会追加记录，不会覆盖 AI 原始结果与 provenance。</p>
        </div>
      </div>
      <form className="grid gap-4 p-4 sm:grid-cols-[10rem_minmax(0,1fr)] sm:p-5" onSubmit={submit}>
        <div>
          <label className="form-label" htmlFor="teacher-mark">老师最终分数</label>
          <input
            id="teacher-mark"
            type="number"
            min={0}
            max={maxMark}
            step={1}
            value={teacherMark}
            onChange={(event) => setTeacherMark(event.target.value)}
            className="text-input"
          />
          <p className="input-hint">整数，0–{maxMark ?? '满分'}</p>
        </div>
        <div>
          <label className="form-label" htmlFor="teacher-reason">复核理由</label>
          <textarea
            id="teacher-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            className="review-textarea"
            rows={3}
            placeholder="写明 best-fit 判断、边界证据或调整原因……"
          />
          <p className="input-hint">至少 10 个字符，作为可追溯审阅记录</p>
        </div>
        {error ? <p className="text-sm text-rose-700 sm:col-span-2" role="alert">{error}</p> : null}
        <button type="submit" disabled={!canSubmit} className="secondary-button sm:col-span-2">
          {submitting ? '正在追加复核记录…' : '提交老师复核'}
        </button>
      </form>
    </section>
  )
}
