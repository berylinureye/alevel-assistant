import type { FormEvent } from 'react'

interface EssayInputProps {
  essayText: string
  sourceReady: boolean
  grading: boolean
  errorMessage: string | null
  onEssayTextChange: (value: string) => void
  onSubmit: () => void
}

function wordCount(value: string): number {
  return value.trim() ? value.trim().split(/\s+/).length : 0
}

const MIN_ESSAY_CHARACTERS = 20
const MAX_ESSAY_CHARACTERS = 50_000

export function EssayInput({
  essayText,
  sourceReady,
  grading,
  errorMessage,
  onEssayTextChange,
  onSubmit,
}: EssayInputProps) {
  const canSubmit =
    sourceReady &&
    essayText.trim().length >= MIN_ESSAY_CHARACTERS &&
    essayText.length <= MAX_ESSAY_CHARACTERS &&
    !grading
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (canSubmit) onSubmit()
  }

  return (
    <section className="panel-card h-fit" aria-labelledby="essay-input-title">
      <div className="panel-heading">
        <span className="step-number" aria-hidden="true">02</span>
        <div>
          <p className="eyebrow">Student response</p>
          <h2 id="essay-input-title" className="section-title">粘贴学生 Essay 原文</h2>
          <p className="section-copy">当前版本只处理已确认的文字，不接收未使用的文件。</p>
        </div>
      </div>

      <form className="space-y-4 p-4 sm:p-5" onSubmit={submit}>
        <div>
          <div className="flex flex-wrap items-end justify-between gap-2">
            <label className="form-label" htmlFor="essay-text">学生 Essay 原文</label>
            <span className="text-xs tabular-nums text-slate-500">
              {wordCount(essayText)} words · {essayText.length} characters
            </span>
          </div>
          <textarea
            id="essay-text"
            value={essayText}
            onChange={(event) => onEssayTextChange(event.target.value)}
            maxLength={MAX_ESSAY_CHARACTERS}
            disabled={!sourceReady || grading}
            className="essay-textarea"
            rows={16}
            placeholder={
              sourceReady
                ? '粘贴学生的完整英文作答，保留原段落与图表说明……'
                : '先完成左侧题源匹配与必要确认，才可输入 Essay。'
            }
          />
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className={sourceReady ? 'text-emerald-700' : 'text-slate-500'}>
              {sourceReady ? '✓ 当前 Essay 将绑定上方精确题源' : '题源尚未准备好'}
            </span>
            <span className="text-slate-400">输入 20–50,000 个字符</span>
          </div>
        </div>

        <button
          type="button"
          disabled
          className="coming-soon-button"
          aria-label="图片 / PDF OCR，即将支持"
        >
          <span aria-hidden="true">▧</span>
          图片 / PDF OCR
          <span className="coming-soon-tag">即将支持</span>
        </button>

        {errorMessage ? (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800" role="alert">
            {errorMessage}
          </div>
        ) : null}

        <button type="submit" disabled={!canSubmit} className="primary-button w-full">
          {grading ? '正在提取证据并批改…' : '开始证据优先批改'}
        </button>
        <p className="text-center text-[11px] leading-5 text-slate-400" aria-live="polite">
          {grading
            ? '依次进行证据提取、AO 最佳匹配与一致性复核。'
            : 'AI 分数是建议；老师复核始终是最终依据。'}
        </p>
      </form>
    </section>
  )
}
