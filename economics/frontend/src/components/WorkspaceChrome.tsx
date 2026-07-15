export function ProductHeader() {
  return (
    <header className="border-b border-slate-200 bg-white/95">
      <div className="mx-auto flex max-w-[90rem] flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6 lg:px-8">
        <div className="flex items-center gap-3">
          <div className="brand-mark" aria-hidden="true">E</div>
          <div>
            <p className="text-sm font-semibold tracking-tight text-slate-950">A-Level Assistant</p>
            <p className="text-xs text-slate-500">Economics · Teacher marking</p>
          </div>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500">
          <span className="h-2 w-2 rounded-full bg-indigo-600" aria-hidden="true" />
          独立经济批改工作区
        </div>
      </div>
    </header>
  )
}

export function WorkspaceIntro() {
  const steps = [
    ['01', '精确题源', 'QP + MS'],
    ['02', '学生原文', 'Paste first'],
    ['03', '证据判分', 'AO best fit'],
    ['04', '老师复核', 'Final authority'],
  ]
  return (
    <div className="mb-7 grid items-end gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(28rem,0.8fr)]">
      <div>
        <p className="eyebrow text-indigo-700">Cambridge 9708 · evidence before score</p>
        <h1 className="mt-2 max-w-3xl text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl">
          经济 Essay 阅卷台
        </h1>
        <p className="mt-3 max-w-2xl text-sm leading-7 text-slate-600">
          先确认完整卷号、题号和 Mark Scheme，再让模型给出可追溯的 AO 判断。AI 提供建议，老师保留最终裁量。
        </p>
      </div>
      <ol className="workflow-rail" aria-label="经济 Essay 批改流程">
        {steps.map(([number, title, caption]) => (
          <li key={number}>
            <span>{number}</span>
            <div><p>{title}</p><small>{caption}</small></div>
          </li>
        ))}
      </ol>
    </div>
  )
}
