import createClient, { type Middleware } from 'openapi-fetch'

import { language, t } from '../i18n'
import type { components, paths } from './schema'

type Schemas = components['schemas']
export type User = Schemas['UserOut']
export type AdminUser = Schemas['UserAdminOut']
export type Environment = Schemas['EnvironmentOut']
export type Role = 'admin' | 'viewer' | 'developer'
export type ClusterCard = Schemas['ClusterCard']
export type PortalInfo = Schemas['PortalIdentity']
export type PortalLink = Schemas['PortalLink']
export type EnvironmentFleet = Schemas['EnvironmentFleet']
export type ClusterDetail = Schemas['ClusterDetail']
export type NodeInfo = Schemas['NodeOut']
export type IndexInfo = Schemas['IndexOut']
export type DataStreamInfo = Schemas['DataStreamOut']
export type EsObjectInfo = Schemas['ObjectOut']
export type Family = Schemas['FamilyOut']
export type FamilyDetail = Schemas['FamilyDetail']
export type FieldInfo = Schemas['FieldOut']
export type TemplateDetail = Schemas['TemplateDetail']
export type FamilyHistory = Schemas['FamilyHistory']
export type MappingVersion = Schemas['VersionOut']
export type MappingBody = Schemas['MappingOut']
export type MappingChange = Schemas['MappingChange']
export type DiskUsageReport = Schemas['DiskUsageOut']
export type SampleResult = Schemas['SamplesOut']
export type Project = Schemas['ProjectOut']
export type ProjectDetail = Schemas['ProjectDetail']
export type ProjectMember = Schemas['MemberOut']
export type OwnershipRule = Schemas['RuleOut']
export type Credential = Schemas['CredentialOut']
export type UnownedFamily = Schemas['UnownedFamily']
export type FieldHit = Schemas['FieldHit']
export type ChangeEvent = Schemas['EventOut']
export type ClusterAdmin = Schemas['ClusterAdminOut']
export type ClusterCreate = Schemas['ClusterCreate']
export type OnboardingRequest = Schemas['RequestOut']
export type RequestSummary = Schemas['RequestSummary']
export type RequestStatus = Schemas['RequestSummary']['status']
export type RequestFormData = Schemas['RequestForm']
export type DatasetData = Schemas['Dataset']
export type FieldSpecData = Schemas['FieldSpec']
export type Recommendation = Schemas['RecommendationOut']
export type DatasetSetup = Schemas['SetupOut']
export type ClusterFit = Schemas['FitOut']
export type Overrides = Schemas['Overrides']
export type DatasetOverrides = Schemas['DatasetOverrides']
export type ProvisioningPlan = Schemas['PlanOut']
export type PlanStep = Schemas['StepOut']
export type NewApiKey = Schemas['NewKey']
export type GuideSection = Schemas['GuideSection']
export type AuditStatus = Schemas['AuditStatus']
export type AuditSummary = Schemas['AuditSummary']
export type AuditPrincipalRow = Schemas['PrincipalRow']
export type AuditTargetRow = Schemas['TargetRow']
export type AuditEvent = Schemas['AuditEventOut']
export type AuditPrincipal = Schemas['PrincipalDetail']
export type AuditTimeline = Schemas['Timeline']
export type AuditSource = Schemas['SourceOut']
export type AuditSources = Schemas['SourcesOut']
export type ProjectLink = Schemas['ProjectLinkOut']
export type AdvisorFinding = Schemas['FindingOut']
export type AdvisorSummary = Schemas['AdvisorSummary']
export type AdvisorRule = Schemas['AdvisorRuleOut']
export type CapacityReport = Schemas['CapacityOut']
export type GrowthReport = Schemas['GrowthOut']
export type ShowbackReport = Schemas['ShowbackOut']
export type RequestTimesReport = Schemas['RequestTimesOut']
export type Guide = Schemas['GuideOut']
export type GuideSummary = Schemas['GuideSummary']
export type GuideInput = Schemas['GuideIn']
export type GuideVersion = Schemas['GuideVersion']
export type GuideVersionDetail = Schemas['GuideVersionDetail']
export type GuideImportResult = Schemas['GuideImportOut']
export type AutomationSummary = Schemas['AutomationSummary']
export type Automation = Schemas['AutomationOut']
export type AutomationSpec = Schemas['AutomationSpec']
export type AutomationField = Schemas['AutomationField']
export type AutomationStep = Schemas['AutomationStep']
export type AutomationStepResult = Schemas['AutomationStepOut']
export type AutomationRun = Schemas['AutomationRunOut']
export type RequestKind = Schemas['RequestSummary']['kind']
export type RequestChange = Schemas['ChangeOut']
export type ProjectReport = Schemas['ProjectReport']
export type ClusterReport = Schemas['ClusterReport']
export type ReportPatternRow = Schemas['ReportPatternRow']
export type ReportSystem = Schemas['ReportSystem']
export type ReportPeriod = Schemas['ReportPeriod']
export type ReportNode = Schemas['ReportNode']
export type ReportWatermark = Schemas['ReportWatermark']
export type ReportMember = Schemas['ReportMember']
export type SystemLink = Schemas['SystemLink']
export type ClusterScan = Schemas['ScanOut']
export type ClusterComponents = Schemas['ComponentsOut']
export type ComponentServer = Schemas['ServerOut']
export type ClusterComponent = Schemas['ComponentOut']
export type InferenceEndpoint = Schemas['ModelOut']
export type ReportNaming = Schemas['NamingOut']
export type ReportCluster = Schemas['ReportCluster']
export type ReportPattern = Schemas['ReportPattern']
export type ReportObject = Schemas['ReportObject']
export type GuideFileInfo = Schemas['GuideFileOut']
export type RunbookLibrary = Schemas['Library']
export type RunbookSummary = Schemas['RunbookSummary']
export type TroubleReport = Schemas['TroubleOut']
export type TroubleTopic = Schemas['TroubleTopic']
export type TroubleFound = Schemas['TroubleFound']
export type Runbook = Schemas['RunbookOut']
export type RunbookFileSummary = Schemas['RunbookFileSummary']
export type RunbookFile = Schemas['RunbookFileOut']
export type RunbookVariable = Schemas['VariableOut']
export type RunbookVersion = Schemas['RunbookVersion']
export type RunbookVersionDetail = Schemas['RunbookVersionDetail']
export type RunbookImport = Schemas['ImportOut']
export type RunbookImportChange = Schemas['ImportChange']
export type RunbookBuiltin = Schemas['BuiltinOut']

/** Answer of "Test connection" (admin). */
export interface ConnectionCheck {
  ok: boolean
  error?: string
  warnings: string[]
  host?: string
  cluster?: { name?: string; uuid?: string; version?: string; build_flavor?: string }
  user?: { username?: string; roles?: string[]; realm?: string; type?: string }
  license?: { type?: string; status?: string; expiry_date?: string } | null
  capabilities?: Record<string, { label: string; ok: boolean; needs: string; reason: string | null; optional?: boolean }>
}

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

let csrfToken: string | null = null
let onUnauthorized: (() => void) | null = null

/** The server issues a CSRF token with the session; every state-changing request must echo it. */
export function setCsrfToken(token: string | null): void {
  csrfToken = token
}

/** Called when the session has expired or was revoked (any 401 outside the auth endpoints). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler
}

const sessionMiddleware: Middleware = {
  onRequest({ request }) {
    // Sentences the server writes (findings, the timeline, errors) come back in the page's language.
    request.headers.set('Accept-Language', language())
    if (csrfToken && UNSAFE_METHODS.has(request.method)) {
      request.headers.set('X-CSRF-Token', csrfToken)
    }
    return request
  },
  onResponse({ request, response }) {
    if (response.status === 401 && !new URL(request.url).pathname.startsWith('/api/auth/')) {
      onUnauthorized?.()
    }
    return response
  },
}

export const api = createClient<paths>({
  baseUrl: window.location.origin,
  credentials: 'same-origin',
  // Resolve fetch at call time (not import time) so tests can intercept it.
  fetch: (request) => globalThis.fetch(request),
})
api.use(sessionMiddleware)

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** Turns FastAPI error bodies ({detail: "..."} or validation lists) into one readable sentence. */
export function errorMessage(error: unknown, response: Response): string {
  if (error && typeof error === 'object' && 'detail' in error) {
    const { detail } = error as { detail: unknown }
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        .map((item) => (item && typeof item === 'object' && 'msg' in item ? String(item.msg) : String(item)))
        .join('; ')
    }
  }
  return response.statusText || t('Request failed ({status})', { status: response.status })
}

/** Returns the response data, or throws ApiError carrying the server's message. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (!result.response.ok) {
    throw new ApiError(result.response.status, errorMessage(result.error, result.response))
  }
  return result.data as T
}
