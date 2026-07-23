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

function nonEmptyString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim().length > 0 ? value : undefined
}

function sha256Digest(value: unknown): string | undefined {
  return typeof value === 'string' && /^[0-9a-f]{64}$/.test(value) ? value : undefined
}

function positiveInteger(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value > 0
    ? value
    : undefined
}

function positiveIntegerArray(value: unknown): number[] | undefined {
  if (
    !Array.isArray(value) ||
    value.length === 0 ||
    !value.every(
      (item): item is number => typeof item === 'number' && Number.isInteger(item) && item > 0,
    )
  ) return undefined
  const pages = [...value]
  if (pages.some((page, index) => index > 0 && page <= pages[index - 1])) {
    return undefined
  }
  return pages
}

function provenancePagesWithOptionalAlias(
  provenanceValue: unknown,
  aliasValue: unknown,
): number[] | undefined {
  const provenancePages = positiveIntegerArray(provenanceValue)
  if (!provenancePages) return undefined
  if (aliasValue === undefined) return provenancePages

  const aliasPages = positiveIntegerArray(aliasValue)
  if (
    !aliasPages ||
    aliasPages.length !== provenancePages.length ||
    aliasPages.some((page, index) => page !== provenancePages[index])
  ) return undefined
  return provenancePages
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

function verificationStatus(value: unknown): VerificationStatus | undefined {
  if (value === 'verified' || value === 'unverified' || value === 'rejected') return value
  return undefined
}

function conservativeVerificationStatus(...values: unknown[]): VerificationStatus | undefined {
  const provided = values.filter((value) => value !== undefined)
  if (provided.length === 0) return undefined
  const statuses = provided.map(verificationStatus)
  if (!statuses.every((status): status is VerificationStatus => status !== undefined)) {
    return undefined
  }
  if (statuses.includes('rejected')) return 'rejected'
  return statuses.every((status) => status === 'verified') ? 'verified' : 'unverified'
}

function sourceConfidence(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1
    ? value
    : undefined
}

function conservativeConfidence(...values: unknown[]): number | undefined {
  const provided = values.filter((value) => value !== undefined)
  if (provided.length === 0) return undefined
  const parsed = provided.map(sourceConfidence)
  return parsed.every((value): value is number => value !== undefined)
    ? Math.min(...parsed)
    : undefined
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

interface RequestIdentity {
  paperCode: string
  paperCanonical: string
  questionNumber: string
}

function normaliseRequestIdentity(
  paperCode: string,
  questionNumber: string,
): RequestIdentity | undefined {
  const paperCanonical = canonicalPaperIdentity(paperCode)
  const canonicalQuestionNumber = canonicalQuestionIdentity(questionNumber)
  if (paperCanonical === undefined || canonicalQuestionNumber === undefined) return undefined
  return {
    paperCode,
    paperCanonical,
    questionNumber: canonicalQuestionNumber,
  }
}

function normaliseResolvedSource(
  payload: JsonRecord,
  requestedPaperCode: string,
  requestedQuestionNumber: string,
): ResolvedSource {
  const provenance = recordAt(payload, 'provenance')
  const identity = normaliseRequestIdentity(requestedPaperCode, requestedQuestionNumber)
  const questionText = nonEmptyString(payload.questionText)
  const maxMark = positiveInteger(payload.maxMark)
  const markSchemeText = nonEmptyString(payload.markSchemeText)
  const qpPages = provenancePagesWithOptionalAlias(
    provenance?.questionPaperPages,
    payload.qpPages,
  )
  const msPages = provenancePagesWithOptionalAlias(
    provenance?.markSchemePages,
    payload.msPages,
  )
  const qpSha256 = sha256Digest(provenance?.qpSha256)
  const msSha256 = sha256Digest(provenance?.msSha256)
  const parserVersion = nonEmptyString(provenance?.parserVersion)
  const sourceFingerprint = sha256Digest(provenance?.sourceFingerprint)
  const provenanceConfidence = sourceConfidence(provenance?.confidence)
  const provenanceStatus = verificationStatus(provenance?.verificationStatus)
  const requiresConfirmationValue = firstBoolean(payload.requiresConfirmation)
  const responseStatus = payload.status

  if (
    !provenance ||
    !identity ||
    !questionText ||
    maxMark === undefined ||
    !markSchemeText ||
    !qpPages ||
    !msPages ||
    !qpSha256 ||
    !msSha256 ||
    !parserVersion ||
    !sourceFingerprint ||
    provenanceConfidence === undefined ||
    provenanceStatus === undefined ||
    requiresConfirmationValue === undefined ||
    (responseStatus !== 'resolved' && responseStatus !== 'requires_confirmation') ||
    typeof provenance.paperCanonical !== 'string' ||
    typeof provenance.questionNumber !== 'string'
  ) {
    throw new ApiError({
      code: 'invalid_response',
      message: '题源响应缺少完整、有效的题目与评分依据。',
      status: 200,
    })
  }

  const rawPaperCodes = [payload.paperCode, provenance.paperCode]
    .filter((value) => value !== undefined)
  const rawPaperCanonicals = [payload.paperCanonical, provenance.paperCanonical]
    .filter((value) => value !== undefined)
  const rawQuestionNumbers = [payload.questionNumber, provenance.questionNumber]
    .filter((value) => value !== undefined)
  if (
    rawPaperCodes.some(
      (value) => typeof value !== 'string' || value !== identity.paperCode,
    ) ||
    rawPaperCanonicals.some(
      (value) => typeof value !== 'string' || value !== identity.paperCanonical,
    ) ||
    rawQuestionNumbers.some(
      (value) =>
        typeof value !== 'string' ||
        canonicalQuestionIdentity(value) !== identity.questionNumber,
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
  if (confidence === undefined || status === undefined) {
    throw new ApiError({
      code: 'invalid_response',
      message: '题源响应包含无效的核验状态或置信度。',
      status: 200,
    })
  }
  if (status === 'rejected' || provenanceStatus === 'rejected') {
    throw new ApiError({
      code: 'invalid_response',
      message: '题源响应标记为已拒绝，不能用于批改。',
      status: 200,
    })
  }
  const requiresConfirmation =
    requiresConfirmationValue ||
    responseStatus === 'requires_confirmation' ||
    status !== 'verified' ||
    confidence < 0.8

  return {
    paperCode: identity.paperCode,
    paperCanonical: identity.paperCanonical,
    questionNumber: identity.questionNumber,
    questionText,
    maxMark,
    genericMarkSchemeText: firstString(payload.genericMarkSchemeText) ?? '',
    markSchemeText,
    indicativeContent: firstString(payload.indicativeContent) ?? '',
    guidance: firstString(payload.guidance) ?? '',
    qpPages,
    msPages,
    extractionConfidence: confidence,
    verificationStatus: status,
    requiresConfirmation,
    provenance: {
      ...provenance,
      paperCanonical: identity.paperCanonical,
      questionNumber: identity.questionNumber,
      qpSha256,
      msSha256,
      questionPaperPages: qpPages,
      markSchemePages: msPages,
      parserVersion,
      confidence: provenanceConfidence,
      verificationStatus: provenanceStatus,
      sourceFingerprint,
    },
  }
}

function asAoName(value: unknown): AoJudgement['ao'] | undefined {
  if (
    value === 'AO1' ||
    value === 'AO2' ||
    value === 'AO3' ||
    value === 'AO1+AO2'
  ) {
    return value
  }
  return undefined
}

function nonNegativeInteger(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
    ? value
    : undefined
}

function stringArray(
  value: unknown,
  { allowEmpty }: { allowEmpty: boolean },
): string[] | undefined {
  if (!Array.isArray(value) || (!allowEmpty && value.length === 0)) return undefined
  return value.every(
    (item): item is string => typeof item === 'string' && item.trim().length > 0,
  ) ? [...value] : undefined
}

function normaliseAoJudgement(value: unknown): AoJudgement | undefined {
  if (!isRecord(value)) return undefined
  const ao = asAoName(value.ao)
  const mark = nonNegativeInteger(value.mark)
  const maxMark = positiveInteger(value.maxMark)
  const level = nonEmptyString(value.level)
  const rationale = nonEmptyString(value.rationale)
  const studentEvidenceQuotes = stringArray(value.studentEvidenceQuotes, { allowEmpty: false })
  const rubricReferences = stringArray(value.rubricReferences, { allowEmpty: false })
  if (
    !ao ||
    mark === undefined ||
    maxMark === undefined ||
    level === undefined ||
    rationale === undefined ||
    !studentEvidenceQuotes ||
    !rubricReferences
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
  if (!Array.isArray(value) || value.length < 2 || value.length > 3) return undefined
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
  const issues = stringArray(value.issues, { allowEmpty: true })
  if (
    isConsistent === undefined ||
    confidence === undefined ||
    !issues
  ) return undefined
  return { isConsistent, confidence, issues }
}

function normaliseEvidence(value: unknown): Record<string, unknown> | undefined {
  if (!isRecord(value)) return undefined
  const fields = [
    'claims',
    'analysisChains',
    'contextualApplication',
    'evaluation',
    'judgement',
    'diagramReferences',
  ] as const
  if (fields.some((field) => !stringArray(value[field], { allowEmpty: true }))) {
    return undefined
  }
  if (!stringArray(value.studentQuotes, { allowEmpty: false })) return undefined
  return value
}

function hasExpectedAoAllocation(judgements: AoJudgement[], maxMark: number): boolean {
  const expected = maxMark === 8
    ? new Map<AoJudgement['ao'], number>([['AO1', 3], ['AO2', 3], ['AO3', 2]])
    : maxMark === 12
      ? new Map<AoJudgement['ao'], number>([['AO1+AO2', 8], ['AO3', 4]])
      : maxMark === 20
        ? new Map<AoJudgement['ao'], number>([['AO1+AO2', 14], ['AO3', 6]])
        : undefined
  if (!expected || judgements.length !== expected.size) return false
  const actual = new Map(judgements.map(({ ao, maxMark: maximum }) => [ao, maximum]))
  return actual.size === judgements.length &&
    [...expected].every(([ao, maximum]) => actual.get(ao) === maximum)
}

function hasCompleteAoCoverage(judgements: AoJudgement[]): boolean {
  const components = judgements.flatMap(({ ao }) =>
    ao === 'AO1+AO2' ? ['AO1', 'AO2'] : [ao],
  )
  return components.length === 3 &&
    new Set(components).size === 3 &&
    components.includes('AO1') &&
    components.includes('AO2') &&
    components.includes('AO3')
}

interface MarkingRunNormalisationContext {
  request?: MarkingRunRequest
  expectedEssaySha256?: string
  expectedRunId?: string
}

function normaliseMarkingRun(
  payload: JsonRecord,
  context: MarkingRunNormalisationContext,
): MarkingRun {
  const { request, expectedEssaySha256, expectedRunId } = context
  const runId = firstString(payload.runId)
  const createdAt = firstString(payload.createdAt)
  const paperCode = firstString(payload.paperCode)
  const paperCanonical = firstString(payload.paperCanonical)
  const questionNumber = firstString(payload.questionNumber)
  const identity = request
    ? normaliseRequestIdentity(request.paperCode, request.questionNumber)
    : paperCode && questionNumber
      ? normaliseRequestIdentity(paperCode, questionNumber)
      : undefined
  const awardedMark = nonNegativeInteger(payload.awardedMark)
  const maxMark = positiveInteger(payload.maxMark)
  const overallLevel = nonEmptyString(payload.overallLevel)
  const needsReview = firstBoolean(payload.needsReview)
  const confidence = gradeConfidence(payload.confidence)
  const aoJudgements = normaliseAoJudgements(payload.aoJudgements)
  const strengths = stringArray(payload.strengths, { allowEmpty: false })
  const limitingFactors = stringArray(payload.limitingFactors, { allowEmpty: false })
  const improvementActions = stringArray(payload.improvementActions, { allowEmpty: false })
  const evidence = normaliseEvidence(payload.evidence)
  const modelReview = normaliseModelReview(payload.modelReview)
  const consistencyIssues = stringArray(payload.consistencyIssues, { allowEmpty: true })
  const provenance = recordAt(payload, 'provenance')
  const provenancePaperCanonical = nonEmptyString(provenance?.paperCanonical)
  const provenanceQuestionNumber = nonEmptyString(provenance?.questionNumber)
  const provenanceQpSha256 = sha256Digest(provenance?.qpSha256)
  const provenanceMsSha256 = sha256Digest(provenance?.msSha256)
  const provenanceEssaySha256 = sha256Digest(provenance?.essaySha256)
  const provenanceParserVersion = nonEmptyString(provenance?.parserVersion)
  const provenanceSourceVerificationStatus = verificationStatus(
    provenance?.sourceVerificationStatus,
  )
  const provenanceSourceConfidence = sourceConfidence(provenance?.sourceConfidence)
  const provenanceSourceConfirmation = firstBoolean(provenance?.sourceConfirmation)
  const provenanceStrategyVersion = nonEmptyString(provenance?.strategyVersion)
  const provenanceOcrStatus = provenance?.ocrStatus
  const provenancePromptVersion = nonEmptyString(provenance?.promptVersion)
  const provenanceModelVersion = nonEmptyString(provenance?.modelVersion)
  const teacherReviews = payload.teacherReviews

  if (
    !identity ||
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
    !strengths ||
    !limitingFactors ||
    !improvementActions ||
    !evidence ||
    modelReview === undefined ||
    !consistencyIssues ||
    !provenance ||
    !provenancePaperCanonical ||
    !provenanceQuestionNumber ||
    !provenanceQpSha256 ||
    !provenanceMsSha256 ||
    !provenanceEssaySha256 ||
    !provenanceParserVersion ||
    provenanceSourceVerificationStatus === undefined ||
    provenanceSourceVerificationStatus === 'rejected' ||
    provenanceSourceConfidence === undefined ||
    provenanceSourceConfirmation === undefined ||
    !provenanceStrategyVersion ||
    provenanceOcrStatus !== 'not_applicable' ||
    !provenancePromptVersion ||
    !provenanceModelVersion ||
    !Array.isArray(teacherReviews)
  ) {
    throw new ApiError({
      code: 'invalid_response',
      message: '批改响应缺少必需字段，结果未被展示。',
      status: 200,
    })
  }

  const provenanceMatchesCreateRequest = !request || (
    expectedEssaySha256 !== undefined &&
    provenanceQpSha256 === request.sourceSnapshot.qpSha256 &&
    provenanceMsSha256 === request.sourceSnapshot.msSha256 &&
    provenanceParserVersion === request.sourceSnapshot.parserVersion &&
    provenanceSourceVerificationStatus === request.sourceSnapshot.verificationStatus &&
    provenanceSourceConfidence === request.sourceSnapshot.confidence &&
    provenanceSourceConfirmation === request.sourceConfirmation &&
    provenanceStrategyVersion === request.strategyVersion &&
    provenanceOcrStatus === request.ocrStatus &&
    provenanceEssaySha256 === expectedEssaySha256
  )

  const awardedSum = aoJudgements.reduce((total, judgement) => total + judgement.mark, 0)
  const maximumSum = aoJudgements.reduce((total, judgement) => total + judgement.maxMark, 0)
  const aoMarksAreInRange = aoJudgements.every(({ mark, maxMark: maximum }) => mark <= maximum)
  const aoQuotesAreGrounded = !request || aoJudgements.every(({ studentEvidenceQuotes }) =>
    studentEvidenceQuotes.every((quote) => request.essayText.includes(quote)),
  )
  const evidenceQuotesAreGrounded = !request || (evidence.studentQuotes as string[]).every(
    (quote) => request.essayText.includes(quote),
  )
  const supportedMaximum = maxMark === 8 || maxMark === 12 || maxMark === 20
  const aoOutputIsConsistent =
    aoMarksAreInRange &&
    hasCompleteAoCoverage(aoJudgements) &&
    hasExpectedAoAllocation(aoJudgements, maxMark) &&
    awardedSum === awardedMark &&
    maximumSum === maxMark &&
    aoQuotesAreGrounded &&
    evidenceQuotesAreGrounded
  const modelIssuesIncluded = modelReview.issues.every((issue) => consistencyIssues.includes(issue))
  const sourceRequiresReview = request
    ? request.sourceSnapshot.verificationStatus !== 'verified' ||
      request.sourceSnapshot.confidence < 0.8
    : provenanceSourceVerificationStatus !== 'verified' ||
      provenanceSourceConfidence < 0.8
  const reviewStateIsConsistent = needsReview
    ? confidence === 'low' && consistencyIssues.length > 0 && modelIssuesIncluded
    : !sourceRequiresReview &&
      consistencyIssues.length === 0 &&
      modelReview.isConsistent &&
      modelReview.issues.length === 0 &&
      modelReview.confidence !== 'low' &&
      confidence === modelReview.confidence &&
      aoOutputIsConsistent
  const identityMatches =
    paperCode === identity.paperCode &&
    paperCanonical === identity.paperCanonical &&
    canonicalQuestionIdentity(questionNumber) === identity.questionNumber &&
    provenancePaperCanonical === identity.paperCanonical &&
    canonicalQuestionIdentity(provenanceQuestionNumber) === identity.questionNumber
  const runIdMatches = expectedRunId === undefined || runId === expectedRunId
  const retrievalAoIsStrict = request !== undefined || aoOutputIsConsistent

  if (
    awardedMark > maxMark ||
    !supportedMaximum ||
    !provenanceMatchesCreateRequest ||
    !reviewStateIsConsistent ||
    !runIdMatches ||
    !retrievalAoIsStrict
  ) {
    throw new ApiError({
      code: 'invalid_response',
      message: '批改响应的分数、AO 分配或复核状态不一致，结果未被展示。',
      status: 200,
    })
  }

  if (!identityMatches) {
    throw new ApiError({
      code: 'invalid_response',
      message: '批改响应与原请求的试卷代码或完整题号不一致。',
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
    paperCode: identity.paperCode,
    paperCanonical: identity.paperCanonical,
    questionNumber: identity.questionNumber,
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
    provenance: {
      ...provenance,
      paperCanonical: identity.paperCanonical,
      questionNumber: identity.questionNumber,
    },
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

async function sha256Utf8(value: string): Promise<string> {
  try {
    const subtle = globalThis.crypto?.subtle
    if (!subtle || typeof TextEncoder === 'undefined') throw new Error('Web Crypto unavailable')
    const digest = await subtle.digest('SHA-256', new TextEncoder().encode(value))
    return [...new Uint8Array(digest)]
      .map((byte) => byte.toString(16).padStart(2, '0'))
      .join('')
  } catch {
    throw new ApiError({
      code: 'invalid_response',
      message: '当前浏览器无法验证 Essay 与批改结果的绑定，结果未被展示。',
      status: 0,
    })
  }
}

export async function createMarkingRun(request: MarkingRunRequest): Promise<MarkingRun> {
  const expectedEssaySha256 = await sha256Utf8(request.essayText)
  const payload = await requestJson('/api/v1/economics/marking-runs', {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(request),
  })
  return normaliseMarkingRun(payload, { request, expectedEssaySha256 })
}

const RUN_ID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

export async function getMarkingRun(runId: string): Promise<MarkingRun> {
  if (!RUN_ID_PATTERN.test(runId)) {
    throw new ApiError({
      code: 'invalid_response',
      message: '最近一次批改记录编号无效。',
      status: 0,
    })
  }
  const payload = await requestJson(
    `/api/v1/economics/marking-runs/${encodeURIComponent(runId)}`,
    { headers: { Accept: 'application/json' } },
  )
  return normaliseMarkingRun(payload, { expectedRunId: runId })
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
  essayText: string,
): Promise<TeacherReviewRecord> {
  const payload = await requestJson(
    `/api/v1/economics/marking-runs/${encodeURIComponent(runId)}/teacher-review`,
    {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ ...request, essayText }),
    },
  )
  return normaliseTeacherReview(payload, runId)
}
