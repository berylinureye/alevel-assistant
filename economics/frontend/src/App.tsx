import { useCallback, useEffect, useRef, useState } from 'react'

import {
  ApiError,
  createMarkingRun,
  getMarkingRun,
  resolvePaperQuestion,
  submitTeacherReview,
} from './api/client'
import { EssayInput } from './components/EssayInput'
import { MarkingResult } from './components/MarkingResult'
import { PaperLookup, type LookupStatus } from './components/PaperLookup'
import { TeacherReview } from './components/TeacherReview'
import { ProductHeader, WorkspaceIntro } from './components/WorkspaceChrome'
import type { MarkingRun, ResolvedSource, TeacherReviewRecord, TeacherReviewRequest } from './types'

type GradingStatus = 'idle' | 'grading' | 'completed' | 'error'

export const RECENT_RUN_STORAGE_KEY = 'economics.recentMarkingRun.v1'

const RUN_ID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

function removeStoredRun(expectedRunId?: string) {
  try {
    if (
      expectedRunId === undefined ||
      localStorage.getItem(RECENT_RUN_STORAGE_KEY) === expectedRunId
    ) {
      localStorage.removeItem(RECENT_RUN_STORAGE_KEY)
    }
  } catch {
    // Storage can be unavailable; restoration remains an optional enhancement.
  }
}

function unexpectedError(caught: unknown, fallback: string): ApiError {
  if (caught instanceof ApiError) return caught
  return new ApiError({
    code: 'unexpected_error',
    message: fallback,
    status: 0,
  })
}

export default function App() {
  const [lookupStatus, setLookupStatus] = useState<LookupStatus>('idle')
  const [lookupError, setLookupError] = useState<ApiError | null>(null)
  const [source, setSource] = useState<ResolvedSource | null>(null)
  const [sourceConfirmed, setSourceConfirmed] = useState(false)
  const [essayText, setEssayText] = useState('')
  const [gradingStatus, setGradingStatus] = useState<GradingStatus>('idle')
  const [gradingError, setGradingError] = useState<ApiError | null>(null)
  const [run, setRun] = useState<MarkingRun | null>(null)
  const [restoredRun, setRestoredRun] = useState(false)
  const [teacherReview, setTeacherReview] = useState<TeacherReviewRecord | null>(null)
  const lookupRequest = useRef(0)
  const gradingRequest = useRef(0)
  const reviewRequest = useRef(0)
  const restorationRequest = useRef(0)

  const clearBoundWork = useCallback(() => {
    restorationRequest.current += 1
    gradingRequest.current += 1
    reviewRequest.current += 1
    setSource(null)
    setSourceConfirmed(false)
    setEssayText('')
    setGradingStatus('idle')
    setGradingError(null)
    setRun(null)
    setRestoredRun(false)
    setTeacherReview(null)
  }, [])

  useEffect(() => {
    let storedRunId: string | null
    try {
      storedRunId = localStorage.getItem(RECENT_RUN_STORAGE_KEY)
    } catch {
      return
    }
    if (!storedRunId) return
    if (!RUN_ID_PATTERN.test(storedRunId)) {
      removeStoredRun(storedRunId)
      return
    }

    const requestId = ++restorationRequest.current
    void getMarkingRun(storedRunId)
      .then((restored) => {
        if (requestId !== restorationRequest.current) return
        setRun(restored)
        setTeacherReview(restored.teacherReviews.at(-1) ?? null)
        setRestoredRun(true)
        setGradingStatus('completed')
      })
      .catch(() => {
        if (requestId !== restorationRequest.current) return
        removeStoredRun(storedRunId)
      })
  }, [])

  const invalidateLookup = useCallback(() => {
    lookupRequest.current += 1
    clearBoundWork()
    setLookupStatus('idle')
    setLookupError(null)
  }, [clearBoundWork])

  const handleResolve = useCallback(async (paperCode: string, questionNumber: string) => {
    const requestId = ++lookupRequest.current
    clearBoundWork()
    setLookupStatus('resolving')
    setLookupError(null)
    try {
      const resolved = await resolvePaperQuestion(paperCode, questionNumber)
      if (requestId !== lookupRequest.current) return
      setSource(resolved)
      setSourceConfirmed(!resolved.requiresConfirmation)
      setLookupStatus('resolved')
    } catch (caught) {
      if (requestId !== lookupRequest.current) return
      setLookupError(unexpectedError(caught, '题源匹配失败，请重试。'))
      setLookupStatus('error')
    }
  }, [clearBoundWork])

  const handleEssayTextChange = useCallback((value: string) => {
    restorationRequest.current += 1
    gradingRequest.current += 1
    reviewRequest.current += 1
    setEssayText(value)
    setGradingStatus('idle')
    setGradingError(null)
    setRun(null)
    setRestoredRun(false)
    setTeacherReview(null)
  }, [])

  const sourceReady = source !== null && (!source.requiresConfirmation || sourceConfirmed)

  const handleGrade = useCallback(async () => {
    if (!source || !sourceReady || essayText.trim().length < 20 || essayText.length > 50_000) return
    const requestId = ++gradingRequest.current
    reviewRequest.current += 1
    setGradingStatus('grading')
    setGradingError(null)
    setRun(null)
    setRestoredRun(false)
    setTeacherReview(null)
    try {
      const nextRun = await createMarkingRun({
        paperCode: source.paperCode,
        questionNumber: source.questionNumber,
        essayText,
        strategyVersion: 'economics-essay-v1',
        sourceConfirmation: source.requiresConfirmation ? sourceConfirmed : false,
        sourceSnapshot: {
          paperCanonical: source.paperCanonical,
          questionNumber: source.questionNumber,
          qpSha256: source.provenance.qpSha256,
          msSha256: source.provenance.msSha256,
          questionPaperPages: source.qpPages,
          markSchemePages: source.msPages,
          parserVersion: source.provenance.parserVersion,
          confidence: source.provenance.confidence,
          verificationStatus: source.provenance.verificationStatus,
          sourceFingerprint: source.provenance.sourceFingerprint,
        },
        ocrStatus: 'not_applicable',
      })
      if (requestId !== gradingRequest.current) return
      if (RUN_ID_PATTERN.test(nextRun.runId)) {
        try {
          localStorage.setItem(RECENT_RUN_STORAGE_KEY, nextRun.runId)
        } catch {
          // A completed result remains usable when storage is unavailable.
        }
      } else {
        removeStoredRun()
      }
      setRun(nextRun)
      setRestoredRun(false)
      setGradingStatus('completed')
    } catch (caught) {
      if (requestId !== gradingRequest.current) return
      setGradingError(unexpectedError(caught, 'Essay 批改失败，请重试。'))
      setGradingStatus('error')
    }
  }, [essayText, source, sourceConfirmed, sourceReady])

  const handleTeacherReview = useCallback(async (request: TeacherReviewRequest) => {
    if (!run) throw new Error('当前没有可复核的批改记录。')
    const runId = run.runId
    const requestId = ++reviewRequest.current
    const review = await submitTeacherReview(runId, request, essayText)
    if (requestId !== reviewRequest.current) return
    setTeacherReview(review)
  }, [essayText, run])

  return (
    <div className="app-shell min-h-screen">
      <ProductHeader />
      <main className="mx-auto max-w-[90rem] px-4 py-7 sm:px-6 lg:px-8 lg:py-10">
        <WorkspaceIntro />

        <div className="workspace-grid">
          <PaperLookup
            status={lookupStatus}
            source={source}
            error={lookupError}
            sourceConfirmed={sourceConfirmed}
            onResolve={handleResolve}
            onInvalidate={invalidateLookup}
            onSourceConfirmedChange={setSourceConfirmed}
          />
          <EssayInput
            essayText={essayText}
            sourceReady={sourceReady}
            grading={gradingStatus === 'grading'}
            errorMessage={gradingError?.message ?? null}
            onEssayTextChange={handleEssayTextChange}
            onSubmit={handleGrade}
          />
        </div>

        {run ? (
          <div className="mt-6 space-y-6 view-enter">
            {restoredRun ? (
              <p className="status-pill status-pill-neutral w-fit" role="status">
                已恢复最近一次批改结果
              </p>
            ) : null}
            <MarkingResult run={run} />
            <TeacherReview
              key={run.runId}
              maxMark={run.maxMark}
              recommendedMark={run.awardedMark}
              submittedReview={teacherReview}
              restored={restoredRun}
              onSubmit={handleTeacherReview}
            />
          </div>
        ) : null}
      </main>
      <footer className="border-t border-slate-200 bg-white/70 px-4 py-5 text-center text-xs text-slate-400">
        Economics 9708 workspace · 题源与评分记录独立于 Mathematics 应用
      </footer>
    </div>
  )
}
