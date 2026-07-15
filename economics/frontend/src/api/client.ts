import type {
  AoJudgement,
  GradeConfidence,
  MarkingRun,
  MarkingRunRequest,
  ResolvedSource,
  TeacherReviewRecord,
  TeacherReviewRequest,
  VerificationStatus,
} from '../types'

interface ErrorEnvelope {
  error?: {
    code?: unknown
    message?: unknown
    details?: unknown
  }
}

type JsonRecord = Record<string, unknown>

const configuredBaseUrl = (import.meta.env.VITE_ECONOMICS_API_BASE_URL ?? '').trim()
const API_BASE_URL = configuredBaseUrl.replace(/\/+$/, '')

export class ApiError extends Error {
  readonly code: string
  readonly details: JsonRecord
  readonly status: number

  constructor({
    code,
    message,
    details = {},
    status,
  }: {
    code: string
    message: string
    details?: JsonRecord
    status: number
  }) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.details = details
    this.status = status
  }
}

function isRecord(value: unknown): value is JsonRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function recordAt(value: JsonRecord, key: string): JsonRecord | undefined {
  const nested = value[key]
  return isRecord(nested) ? nested : undefined
}

function firstString(...values: unknown[]): string | undefined {
  return values.find((value): value is string => typeof value === 'string')
}

function firstNumber(...values: unknown[]): number | undefined {
  return values.find(
    (value): value is number => typeof value === 'number' && Number.isFinite(value),
  )
}

function firstBoolean(...values: unknown[]): boolean | undefined {
  return values.find((value): value is boolean => typeof value === 'boolean')
}

function numberArray(value: unknown): number[] {
  if (!Array.isArray(value)) return []
  return value.filter(
    (item): item is number => typeof item === 'number' && Number.isInteger(item) && item > 0,
  )
}

function endpoint(path: string): string {
  return `${API_BASE_URL}${path}`
}

async function readJson(response: Response): Promise<unknown> {
  const contentType = response.headers.get('content-type') ?? ''
  if (!contentType.toLowerCase().includes('application/json')) {
    throw new ApiError({
      code: 'invalid_response',
      message: '经济批改服务返回了无法识别的响应。',
      status: response.status,
    })
  }

  try {
    return await response.json()
  } catch {
    throw new ApiError({
      code: 'invalid_response',
      message: '经济批改服务返回了无效的 JSON。',
      status: response.status,
    })
  }
}

async function requestJson(path: string, init: RequestInit): Promise<JsonRecord> {
  let response: Response
  try {
    response = await fetch(endpoint(path), init)
  } catch {
    throw new ApiError({
      code: 'network_error',
      message: '无法连接经济批改服务，请确认后端已经启动。',
      status: 0,
    })
  }

  const payload = await readJson(response)
  if (!response.ok) {
    const envelope = isRecord(payload) ? (payload as ErrorEnvelope) : {}
    const error = envelope.error
    throw new ApiError({
      code: typeof error?.code === 'string' ? error.code : `http_${response.status}`,
      message:
        typeof error?.message === 'string'
          ? error.message
          : '经济批改服务暂时无法完成这个请求。',
      details: isRecord(error?.details) ? error.details : {},
      status: response.status,
    })
  }

  if (!isRecord(payload)) {
    throw new ApiError({
      code: 'invalid_response',
      message: '经济批改服务返回的数据格式不完整。',
      status: response.status,
    })
  }
  return payload
}

function verificationStatus(value: unknown): VerificationStatus {
  if (value === 'verified' || value === 'rejected') return value
  return 'unverified'
}

function conservativeVerificationStatus(...values: unknown[]): VerificationStatus {
  const provided = values.filter((value) => value !== undefined)
  if (provided.length === 0) return 'unverified'
  const statuses = provided.map(verificationStatus)
  if (statuses.includes('rejected')) return 'rejected'
  return statuses.every((status) => status === 'verified') ? 'verified' : 'unverified'
}

function conservativeConfidence(...values: unknown[]): number {
  const provided = values.filter((value) => value !== undefined)
  if (provided.length === 0) return 0
  if (
    !provided.every(
      (value): value is number =>
        typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1,
    )
  ) return 0
  return Math.min(...provided)
}

const sessionCodes: Record<string, 's' | 'w' | 'm'> = {
  'M/J': 's',
  'O/N': 'w',
  'F/M': 'm',
}

function canonicalPaperIdentity(value: string): string | undefined {
  const match = /^(9708)\/([1-9]{2})\/(M\/J|O\/N|F\/M)\/([0-9]{2})$/.exec(value)
  if (!match) return undefined
  const [, subject, paperVariant, session, year] = match
  return `${subject}_${sessionCodes[session]}${year}_${paperVariant}`
}

function canonicalQuestionIdentity(value: string): string | undefined {
  const match = /^([1-9][0-9]*)(?:\(([a-z])\)|([a-z]))?$/.exec(value)
  if (!match) return undefined
  const [, number, parenthesisedSubpart, compactSubpart] = match
  const subpart = parenthesisedSubpart ?? compactSubpart
  return subpart ? `${number}(${subpart})` : number
}

function normaliseResolvedSource(
  payload: JsonRecord,
  requestedPaperCode: string,
  requestedQuestionNumber: string,
): ResolvedSource {
  const provenance = recordAt(payload, 'provenance') ?? {}
  const questionText = firstString(payload.questionText)
  const rawPaperIdentities = [payload.paperCanonical, provenance.paperCanonical]
    .filter((value) => value !== undefined)
  const rawQuestionIdentities = [payload.questionNumber, provenance.questionNumber]
    .filter((value) => value !== undefined)

  if (
    !questionText ||
    rawPaperIdentities.length === 0 ||
    rawQuestionIdentities.length === 0 ||
    !rawPaperIdentities.every((value): value is string => typeof value === 'string') ||
    !rawQuestionIdentities.every((value): value is string => typeof value === 'string')
  ) {
    throw new ApiError({
      code: 'invalid_response',
      message: '题源响应缺少题目或来源标识。',
      status: 200,
    })
  }

  const expectedPaperCanonical = canonicalPaperIdentity(requestedPaperCode)
  const expectedQuestionNumber = canonicalQuestionIdentity(requestedQuestionNumber)
  if (
    expectedPaperCanonical === undefined ||
    expectedQuestionNumber === undefined ||
    rawPaperIdentities.some((identity) => identity !== expectedPaperCanonical) ||
    rawQuestionIdentities.some(
      (identity) => canonicalQuestionIdentity(identity) !== expectedQuestionNumber,
    )
  ) {
    throw new ApiError({
      code: 'invalid_response',
      message: '题源响应与请求的试卷代码或完整题号不一致。',
      status: 200,
    })
  }

  const confidence = conservativeConfidence(
    payload.extractionConfidence,
    provenance.confidence,
  )
  const status = conservativeVerificationStatus(
    payload.verificationStatus,
    provenance.verificationStatus,
  )
  if (status === 'rejected') {
    throw new ApiError({
      code: 'invalid_response',
      message: '题源响应标记为已拒绝，不能用于批改。',
      status: 200,
    })
  }
  const requiresConfirmation =
    (firstBoolean(payload.requiresConfirmation) ?? false) ||
    status !== 'verified' ||
    confidence < 0.8

  return {
    paperCode: requestedPaperCode,
    paperCanonical: expectedPaperCanonical,
    questionNumber: expectedQuestionNumber,
    questionText,
    maxMark: firstNumber(payload.maxMark) ?? null,
    genericMarkSchemeText: firstString(payload.genericMarkSchemeText) ?? '',
    markSchemeText: firstString(payload.markSchemeText) ?? '',
    indicativeContent: firstString(payload.indicativeContent) ?? '',
    guidance: firstString(payload.guidance) ?? '',
    qpPages: numberArray(payload.qpPages ?? provenance.questionPaperPages),
    msPages: numberArray(payload.msPages ?? provenance.markSchemePages),
    extractionConfidence: confidence,
    verificationStatus: status,
    requiresConfirmation,
    provenance,
  }
}

function asAoName(value: unknown): AoJudgement['ao'] | undefined {
  const normalised = typeof value === 'string' ? value.toUpperCase().replace(/\s/g, '') : ''
  if (
    normalised === 'AO1' ||
    normalised === 'AO2' ||
    normalised === 'AO3' ||
    normalised === 'AO1+AO2'
  ) {
    return normalised
  }
  return undefined
}

function normaliseAoJudgement(value: unknown): AoJudgement | undefined {
  if (!isRecord(value)) return undefined
  const ao = asAoName(value.ao)
  const mark = firstNumber(value.mark)
  const maxMark = firstNumber(value.maxMark)
  const level = firstString(value.level)
  const rationale = firstString(value.rationale)
  const studentEvidenceQuotes = value.studentEvidenceQuotes
  const rubricReferences = value.rubricReferences
  if (
    !ao ||
    mark === undefined ||
    maxMark === undefined ||
    level === undefined ||
    rationale === undefined ||
    !Array.isArray(studentEvidenceQuotes) ||
    !studentEvidenceQuotes.every((item) => typeof item === 'string') ||
    !Array.isArray(rubricReferences) ||
    !rubricReferences.every((item) => typeof item === 'string')
  ) return undefined
  return {
    ao,
    mark,
    maxMark,
    level,
    rationale,
    studentEvidenceQuotes,
    rubricReferences,
  }
}

function normaliseAoJudgements(value: unknown): AoJudgement[] | undefined {
  if (!Array.isArray(value)) return undefined
  const judgements = value.map(normaliseAoJudgement)
  return judgements.every((item): item is AoJudgement => item !== undefined)
    ? judgements
    : undefined
}

function gradeConfidence(value: unknown): GradeConfidence | undefined {
  return value === 'high' || value === 'medium' || value === 'low' ? value : undefined
}

function normaliseModelReview(value: unknown): MarkingRun['modelReview'] | undefined {
  if (!isRecord(value)) return undefined
  const isConsistent = firstBoolean(value.isConsistent)
  const confidence = gradeConfidence(value.confidence)
  const issues = value.issues
  if (
    isConsistent === undefined ||
    confidence === undefined ||
    !Array.isArray(issues) ||
    !issues.every((item) => typeof item === 'string')
  ) return undefined
  return { isConsistent, confidence, issues }
}

function normaliseMarkingRun(payload: JsonRecord): MarkingRun {
  const runId = firstString(payload.runId)
  const createdAt = firstString(payload.createdAt)
  const paperCode = firstString(payload.paperCode)
  const paperCanonical = firstString(payload.paperCanonical)
  const questionNumber = firstString(payload.questionNumber)
  const awardedMark = firstNumber(payload.awardedMark)
  const maxMark = firstNumber(payload.maxMark)
  const overallLevel = firstString(payload.overallLevel)
  const needsReview = firstBoolean(payload.needsReview)
  const confidence = gradeConfidence(payload.confidence)
  const aoJudgements = normaliseAoJudgements(payload.aoJudgements)
  const strengths = payload.strengths
  const limitingFactors = payload.limitingFactors
  const improvementActions = payload.improvementActions
  const evidence = payload.evidence
  const modelReview = normaliseModelReview(payload.modelReview)
  const consistencyIssues = payload.consistencyIssues
  const provenance = payload.provenance
  const teacherReviews = payload.teacherReviews

  if (
    !runId ||
    !createdAt ||
    !paperCode ||
    !paperCanonical ||
    !questionNumber ||
    awardedMark === undefined ||
    maxMark === undefined ||
    overallLevel === undefined ||
    needsReview === undefined ||
    confidence === undefined ||
    aoJudgements === undefined ||
    !Array.isArray(strengths) ||
    !strengths.every((item) => typeof item === 'string') ||
    !Array.isArray(limitingFactors) ||
    !limitingFactors.every((item) => typeof item === 'string') ||
    !Array.isArray(improvementActions) ||
    !improvementActions.every((item) => typeof item === 'string') ||
    !isRecord(evidence) ||
    modelReview === undefined ||
    !Array.isArray(consistencyIssues) ||
    !consistencyIssues.every((item) => typeof item === 'string') ||
    !isRecord(provenance) ||
    !Array.isArray(teacherReviews)
  ) {
    throw new ApiError({
      code: 'invalid_response',
      message: '批改响应缺少必需字段，结果未被展示。',
      status: 200,
    })
  }

  let parsedTeacherReviews: TeacherReviewRecord[]
  try {
    parsedTeacherReviews = teacherReviews.map((review) => {
      if (!isRecord(review)) throw new Error('invalid teacher review')
      return normaliseTeacherReview(review, runId)
    })
  } catch {
    throw new ApiError({
      code: 'invalid_response',
      message: '批改响应包含无效的老师复核记录。',
      status: 200,
    })
  }

  return {
    runId,
    createdAt,
    paperCode,
    paperCanonical,
    questionNumber,
    awardedMark,
    maxMark,
    overallLevel,
    needsReview,
    confidence,
    aoJudgements,
    strengths,
    limitingFactors,
    improvementActions,
    evidence,
    modelReview,
    consistencyIssues,
    provenance,
    teacherReviews: parsedTeacherReviews,
  }
}

export async function resolvePaperQuestion(
  paperCode: string,
  questionNumber: string,
): Promise<ResolvedSource> {
  const query = new URLSearchParams({
    paper_code: paperCode.trim(),
    question_number: questionNumber.trim(),
  })
  const payload = await requestJson(`/api/v1/economics/papers/resolve?${query.toString()}`, {
    headers: { Accept: 'application/json' },
  })
  return normaliseResolvedSource(payload, paperCode.trim(), questionNumber.trim())
}

export async function createMarkingRun(request: MarkingRunRequest): Promise<MarkingRun> {
  const payload = await requestJson('/api/v1/economics/marking-runs', {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(request),
  })
  return normaliseMarkingRun(payload)
}

function normaliseTeacherReview(payload: JsonRecord, runId: string): TeacherReviewRecord {
  const reviewId = firstString(payload.reviewId)
  const returnedRunId = firstString(payload.runId)
  const sequence = firstNumber(payload.sequence)
  const teacherMark = firstNumber(payload.teacherMark)
  const reason = firstString(payload.reason)
  const createdAt = firstString(payload.createdAt)
  if (
    !reviewId ||
    !returnedRunId ||
    returnedRunId !== runId ||
    sequence === undefined ||
    !Number.isInteger(sequence) ||
    sequence < 1 ||
    teacherMark === undefined ||
    reason === undefined ||
    createdAt === undefined
  ) {
    throw new ApiError({
      code: 'invalid_response',
      message: '老师复核已提交，但服务未返回完整的复核记录。',
      status: 200,
    })
  }
  return {
    reviewId,
    runId: returnedRunId,
    sequence,
    teacherMark,
    reason,
    createdAt,
  }
}

export async function submitTeacherReview(
  runId: string,
  request: TeacherReviewRequest,
): Promise<TeacherReviewRecord> {
  const payload = await requestJson(
    `/api/v1/economics/marking-runs/${encodeURIComponent(runId)}/teacher-review`,
    {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(request),
    },
  )
  return normaliseTeacherReview(payload, runId)
}
