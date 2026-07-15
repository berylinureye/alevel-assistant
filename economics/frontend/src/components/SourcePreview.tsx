import type { ApiError } from '../api/client'
import type { ResolvedSource } from '../types'

function pagesLabel(prefix: 'QP' | 'MS', pages: number[]): string {
  if (pages.length === 0) return `${prefix} 页码待核`
  const sorted = [...pages].sort((left, right) => left - right)
  const continuous = sorted.every((page, index) => index === 0 || page === sorted[index - 1] + 1)
  const range = continuous && sorted.length > 1
    ? `${sorted[0]}–${sorted[sorted.length - 1]}`
    : sorted.join('、')
  return `${prefix} 第 ${range} 页`
}

export function SourceError({ error }: { error: ApiError }) {
  const available = error.details.availableQuestionNumbers
  return (
    <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3" role="alert">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm font-semibold text-rose-900">未能匹配这个精确题源</p>
        <code className="rounded bg-white/80 px-1.5 py-0.5 text-xs text-rose-700">
          {error.code}
        </code>
      </div>
      <p className="mt-1.5 text-sm leading-6 text-rose-800">{error.message}</p>
      {Array.isArray(available) && available.every((item) => typeof item === 'string') ? (
        <p className="mt-2 text-xs text-rose-700">
          这份卷已收录题号：{available.join('、')}
        </p>
      ) : null}
    </div>
  )
}

export function SourcePreview({
  source,
  confirmed,
  onConfirmedChange,
}: {
  source: ResolvedSource
  confirmed: boolean
  onConfirmedChange: (value: boolean) => void
}) {
  const isVerified = source.verificationStatus === 'verified'
  return (
    <section className="source-preview mt-5" aria-labelledby="resolved-source-title">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-4 py-4 sm:px-5">
        <div>
          <p className="eyebrow">精确匹配结果</p>
          <h3 id="resolved-source-title" className="mt-1 text-lg font-semibold text-slate-950">
            {source.questionNumber}
            <span className="ml-2 text-sm font-medium text-slate-500">
              {source.maxMark === null ? '分值待核' : `${source.maxMark} 分`}
            </span>
          </h3>
        </div>
        <span className={isVerified ? 'status-pill status-pill-verified' : 'status-pill status-pill-warning'}>
          {isVerified ? '题源已核验' : '来源尚未人工核验'}
        </span>
      </div>

      <div className="space-y-4 px-4 py-4 sm:px-5">
        <div>
          <p className="field-caption">试题原文</p>
          <p className="mt-2 whitespace-pre-wrap text-sm leading-7 text-slate-800">{source.questionText}</p>
        </div>
        <dl className="grid gap-2 sm:grid-cols-2">
          <div className="provenance-cell"><dt>Question paper</dt><dd>{pagesLabel('QP', source.qpPages)}</dd></div>
          <div className="provenance-cell"><dt>Mark scheme</dt><dd>{pagesLabel('MS', source.msPages)}</dd></div>
          <div className="provenance-cell"><dt>索引</dt><dd>{source.paperCanonical}</dd></div>
          <div className="provenance-cell">
            <dt>提取置信度</dt>
            <dd>{Math.round(source.extractionConfidence * 100)}% · {source.verificationStatus}</dd>
          </div>
        </dl>
        <details className="source-details">
          <summary>查看本题 Mark Scheme 依据</summary>
          <div className="mt-3 space-y-3 border-t border-slate-200 pt-3 text-xs leading-6 text-slate-700">
            {source.genericMarkSchemeText ? (
              <div>
                <p className="font-semibold text-slate-900">通用等级与 AO 规则</p>
                <p className="mt-1 whitespace-pre-wrap">{source.genericMarkSchemeText}</p>
              </div>
            ) : null}
            <div>
              <p className="font-semibold text-slate-900">本题评分块</p>
              <p className="mt-1 whitespace-pre-wrap">
                {source.markSchemeText || '本题评分块未返回文本，请老师复核来源。'}
              </p>
            </div>
          </div>
        </details>
        {source.requiresConfirmation ? (
          <label className="confirmation-check">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(event) => onConfirmedChange(event.target.checked)}
              className="mt-0.5 h-4 w-4 shrink-0 accent-indigo-700"
            />
            <span>
              <strong>我已核对当前题目与评分标准，确认它们属于这个完整题号。</strong>
              <small>确认只绑定当前 {source.paperCanonical} · {source.questionNumber}；更改题号后会失效。</small>
            </span>
          </label>
        ) : (
          <p className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-800">
            已核验题源，可直接进入 Essay 批改。
          </p>
        )}
      </div>
    </section>
  )
}
