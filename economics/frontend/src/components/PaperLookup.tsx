import type { FormEvent } from 'react'
import { useState } from 'react'

import type { ApiError } from '../api/client'
import type { ResolvedSource } from '../types'
import { SourceError, SourcePreview } from './SourcePreview'

export type LookupStatus = 'idle' | 'resolving' | 'resolved' | 'error'

interface PaperLookupProps {
  status: LookupStatus
  source: ResolvedSource | null
  error: ApiError | null
  sourceConfirmed: boolean
  onResolve: (paperCode: string, questionNumber: string) => void
  onInvalidate: () => void
  onSourceConfirmedChange: (confirmed: boolean) => void
}

export function PaperLookup({
  status,
  source,
  error,
  sourceConfirmed,
  onResolve,
  onInvalidate,
  onSourceConfirmedChange,
}: PaperLookupProps) {
  const [paperCode, setPaperCode] = useState('9708/22/M/J/24')
  const [questionNumber, setQuestionNumber] = useState('2(b)')

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!paperCode.trim() || !questionNumber.trim() || status === 'resolving') return
    onResolve(paperCode.trim(), questionNumber.trim())
  }

  return (
    <section className="panel-card" aria-labelledby="paper-lookup-title">
      <div className="panel-heading">
        <span className="step-number" aria-hidden="true">01</span>
        <div>
          <p className="eyebrow">Grounding source</p>
          <h2 id="paper-lookup-title" className="section-title">先锁定真题与评分标准</h2>
          <p className="section-copy">手动输入完整编号；系统不会按题意猜测卷子。</p>
        </div>
      </div>

      <form className="grid gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_8rem] sm:p-5" onSubmit={submit}>
        <div>
          <label className="form-label" htmlFor="paper-code">试卷代码</label>
          <input
            id="paper-code"
            value={paperCode}
            onChange={(event) => {
              setPaperCode(event.target.value)
              onInvalidate()
            }}
            className="text-input"
            placeholder="9708/22/M/J/24"
            autoComplete="off"
            spellCheck={false}
          />
          <p className="input-hint">格式：科目 / 卷号 / 考季 / 年份</p>
        </div>
        <div>
          <label className="form-label" htmlFor="question-number">完整题号</label>
          <input
            id="question-number"
            value={questionNumber}
            onChange={(event) => {
              setQuestionNumber(event.target.value)
              onInvalidate()
            }}
            className="text-input"
            placeholder="2(b)"
            autoComplete="off"
            spellCheck={false}
          />
          <p className="input-hint">必须包含小问</p>
        </div>
        <button
          type="submit"
          disabled={!paperCode.trim() || !questionNumber.trim() || status === 'resolving'}
          className="primary-button sm:col-span-2"
        >
          {status === 'resolving' ? '正在匹配…' : '匹配题目与评分标准'}
        </button>
      </form>

      <div className="px-4 pb-4 sm:px-5 sm:pb-5" aria-live="polite">
        {status === 'idle' ? (
          <div className="empty-state">
            <span className="empty-state-mark" aria-hidden="true">↳</span>
            <div>
              <p className="font-medium text-slate-800">先输入完整试卷代码与题号</p>
              <p className="mt-1 text-xs leading-5 text-slate-500">例如 9708/22/M/J/24 与 2(b)，不会自动推断。</p>
            </div>
          </div>
        ) : null}
        {status === 'resolving' ? (
          <div className="loading-state" role="status">
            <span className="loading-line" aria-hidden="true" />
            <div>
              <p className="font-medium text-slate-800">正在匹配本地 QP / MS…</p>
              <p className="mt-1 text-xs text-slate-500">只查找这个完整编号，不进行语义猜测。</p>
            </div>
          </div>
        ) : null}
        {status === 'error' && error ? <SourceError error={error} /> : null}
        {status === 'resolved' && source ? (
          <SourcePreview
            source={source}
            confirmed={sourceConfirmed}
            onConfirmedChange={onSourceConfirmedChange}
          />
        ) : null}
      </div>
    </section>
  )
}
