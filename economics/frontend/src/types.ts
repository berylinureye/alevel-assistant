export type VerificationStatus = 'verified' | 'unverified' | 'rejected'

export interface SourceProvenance {
  paperCanonical: string
  questionNumber: string
  qpSha256: string
  msSha256: string
  questionPaperPages: number[]
  markSchemePages: number[]
  parserVersion: string
  confidence: number
  verificationStatus: Exclude<VerificationStatus, 'rejected'>
  sourceFingerprint: string
  [key: string]: unknown
}

export interface ResolvedSource {
  paperCode: string
  paperCanonical: string
  questionNumber: string
  questionText: string
  maxMark: number
  genericMarkSchemeText: string
  markSchemeText: string
  indicativeContent: string
  guidance: string
  qpPages: number[]
  msPages: number[]
  extractionConfidence: number
  verificationStatus: Exclude<VerificationStatus, 'rejected'>
  requiresConfirmation: boolean
  provenance: SourceProvenance
}

export interface MarkingRunRequest {
  paperCode: string
  questionNumber: string
  essayText: string
  strategyVersion: string
  sourceConfirmation: boolean
  sourceSnapshot: SourceSnapshot
  ocrStatus: 'not_applicable'
}

export interface SourceSnapshot {
  paperCanonical: string
  questionNumber: string
  qpSha256: string
  msSha256: string
  questionPaperPages: number[]
  markSchemePages: number[]
  parserVersion: string
  confidence: number
  verificationStatus: Exclude<VerificationStatus, 'rejected'>
  sourceFingerprint: string
}

export interface AoJudgement {
  ao: 'AO1' | 'AO2' | 'AO3' | 'AO1+AO2'
  mark: number
  maxMark: number
  level: string
  rationale: string
  studentEvidenceQuotes: string[]
  rubricReferences: string[]
}

export type GradeConfidence = 'high' | 'medium' | 'low'

export interface ModelReview {
  isConsistent: boolean
  issues: string[]
  confidence: GradeConfidence
}

export interface MarkingRun {
  runId: string
  createdAt: string
  paperCode: string
  paperCanonical: string
  questionNumber: string
  awardedMark: number
  maxMark: number
  overallLevel: string
  needsReview: boolean
  confidence: GradeConfidence
  aoJudgements: AoJudgement[]
  strengths: string[]
  limitingFactors: string[]
  improvementActions: string[]
  evidence: Record<string, unknown>
  modelReview: ModelReview
  consistencyIssues: string[]
  provenance: {
    paperCanonical: string
    questionNumber: string
    [key: string]: unknown
  }
  teacherReviews: TeacherReviewRecord[]
}

export interface TeacherReviewRequest {
  teacherMark: number
  reason: string
}

export interface TeacherReviewRecord extends TeacherReviewRequest {
  reviewId: string
  runId: string
  sequence: number
  createdAt: string
}
