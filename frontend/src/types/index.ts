export type Locale = "en" | "am" | "om" | "ti";
export type BackendLang = "en" | "am" | "om" | "ti";

export type Role = "anonymous" | "user" | "advocate" | "super_admin";

export type VerificationStatus =
  | "unverified"
  | "pending"
  | "verified"
  | "rejected";

export type Severity = "none" | "low" | "medium" | "high" | "critical";

export type CaseStatus = "open" | "archived" | "shared";

export type CaseCategory =
  | "sextortion"
  | "threat"
  | "harassment"
  | "doxxing_threat"
  | "stalking"
  | "impersonation"
  | "other";

export type EvidenceSource = "app" | "telegram" | "share";

export type EvidenceType =
  | "screenshot"
  | "message"
  | "audio"
  | "video"
  | "link"
  | "document";

export type ConsentPurpose =
  | "deep_check"
  | "ocr_fallback"
  | "llm_image"
  | "telegram_ingest"
  | "insights"
  | "advocate_share";

// ------------------------------------------------------------------ Backend API wire schemas
// Generated from Backend/docs/openapi.json (`npm run gen:api`). Do not hand-edit these shapes:
// a backend change shows up here as a type error instead of a runtime surprise.
import type { components } from "@/lib/api/schema";

type Schemas = components["schemas"];

export type MeOut = Schemas["MeOut"];
export type CodeRegisterOut = Schemas["CodeRegisterOut"];
export type SessionOut = Schemas["SessionOut"];
export type ConsentsOut = Schemas["ConsentsOut"];
export type KdfParams = Schemas["KdfParams"];
export type KeySlot = Schemas["KeySlot-Output"];
export type KeySlotIn = Schemas["KeySlot-Input"];
export type KeyBagIn = Schemas["KeyBagIn"];
export type KeyBagOut = Schemas["KeyBagOut"];
export type DetectSpanModel = Schemas["SpanModel"];
export type DangerModel = Schemas["DangerModel"];
export type ExplanationModel = Schemas["ExplanationModel"];
export type DetectResultModel = Schemas["DetectResultModel"];
export type DeepDetectResultModel = Schemas["DeepDetectResultModel"];
export type RedactPlaceholderModel = Schemas["RedactPlaceholderModel"];
export type RedactPreviewOut = Schemas["RedactPreviewOut"];
export type ScreenshotDetectOut = Schemas["ScreenshotDetectOut"];
export type CaseOut = Schemas["CaseOut"];
export type ReceiptOut = Schemas["ReceiptOut"];
export type ItemOut = Schemas["ItemOut"];
export type ItemCreateOut = Schemas["ItemCreateOut"];
export type ChainLinkOut = Schemas["ChainLinkOut"];
export type CaseChainOut = Schemas["CaseChainOut"];
export type PackManifestOut = Schemas["app__vault__packs_router__ManifestOut"];
export type RenderIn = Schemas["RenderIn"];
export type RenderItemIn = Schemas["RenderItemIn"];
export type VerifyIn = Schemas["VerifyIn"];
export type VerifyOut = Schemas["VerifyOut"];
export type HashRegisterIn = Schemas["HashRegisterIn"];
export type HashOut = Schemas["HashOut"];
export type HashCheckIn = Schemas["HashCheckIn"];
export type HashCheckOut = Schemas["HashCheckOut"];
export type HashMatchOut = Schemas["HashMatchOut"];
export type GroupBlocklistIn = Schemas["GroupBlocklistIn"];
export type GroupBlocklistOut = Schemas["GroupBlocklistOut"];
export type CodeRedStepsOut = Schemas["CodeRedStepsOut"];
export type TakedownPackIn = Schemas["TakedownPackIn"];
export type TakedownPackOut = Schemas["TakedownPackOut"];
export type PlatformPackOut = Schemas["PlatformPackOut"];
export type InviteIn = Schemas["InviteIn"];
export type InviteOut = Schemas["InviteOut"];
export type ContactOut = Schemas["ContactOut"];
export type AcceptIn = Schemas["AcceptIn"];
export type AcceptOut = Schemas["AcceptOut"];
export type PublicKeyIn = Schemas["PublicKeyIn"];
export type AlertIn = Schemas["AlertIn"];
export type AlertOut = Schemas["AlertOut"];
export type DangerProtocolIn = Schemas["DangerProtocolIn"];
export type DangerProtocolOut = Schemas["DangerProtocolOut"];
export type GrantIn = Schemas["GrantIn"];
export type GrantItemIn = Schemas["GrantItemIn"];
export type RevokeIn = Schemas["RevokeIn"];
export type TakeoverOut = Schemas["TakeoverOut"];
export type TakeoverItemOut = Schemas["TakeoverItemOut"];
export type QuestionsOut = Schemas["QuestionsOut"];
export type QuestionOut = Schemas["QuestionOut"];
export type StalkingEvalIn = Schemas["StalkingEvalIn"];
export type StalkingEvalOut = Schemas["StalkingEvalOut"];
export type RankedActionOut = Schemas["RankedActionOut"];
export type PileOnIn = Schemas["PileOnIn"];
export type PileOnOut = Schemas["PileOnOut"];
export type ClusterOut = Schemas["ClusterOut"];
export type OrgSummary = Schemas["OrgSummary"];
export type PreviewOut = Schemas["PreviewOut"];
export type RecipientOut = Schemas["RecipientOut"];
export type ShareIn = Schemas["ShareIn"];
export type ShareItemIn = Schemas["ShareItemIn"];
export type DraftOut = Schemas["DraftOut"];
export type DraftItemOut = Schemas["DraftItemOut"];
export type ShareOut = Schemas["ShareOut"];
export type ThreadOut = Schemas["ThreadOut"];
export type MessageIn = Schemas["MessageIn"];
export type MessageOut = Schemas["MessageOut"];
export type Posted = Schemas["Posted"];
export type MfaEnrollOut = Schemas["MfaEnrollOut"];
export type MfaVerifyIn = Schemas["MfaVerifyIn"];
export type MfaVerifyOut = Schemas["MfaVerifyOut"];
export type MemberOut = Schemas["MemberOut"];
export type MemberIn = Schemas["MemberIn"];
export type SubscriptionOut = Schemas["SubscriptionOut"];
export type InboxEntry = Schemas["InboxEntry"];
export type AdminCaseOut = Schemas["AdminCaseOut"];
export type AdminItemOut = Schemas["AdminItemOut"];
export type StatusIn = Schemas["StatusIn"];
export type TriageSaveIn = Schemas["TriageSaveIn"];
export type NoteIn = Schemas["NoteIn"];
export type NoteOut = Schemas["NoteOut"];
export type AdminReferralOut = Schemas["AdminReferralOut"];
export type ReferralServiceOut = Schemas["ReferralServiceOut"];
export type ReferIn = Schemas["ReferIn"];
export type AuditOut = Schemas["AuditOut"];
export type TriageOut = Schemas["TriageOut"];
export type SummaryOut = Schemas["app__advocate__schemas__SummaryOut"];
export type ActionsOut = Schemas["ActionsOut"];
export type ReportOut = Schemas["ReportOut"];
export type TranslateOut = Schemas["TranslateOut"];

// ------------------------------------------------------------------ UI View Models

export interface UserSession {
  userId: string;
  displayName: string;
  role: Role;
  tier: number;
  verificationStatus: VerificationStatus;
  locale: Locale;
  loginKinds?: string[];
  expiresAt?: string;
}

export interface Evidence {
  id: string;
  caseId: string;
  seq?: number;
  type: EvidenceType;
  title: string;
  sourcePlatform?: EvidenceSource | "tiktok" | "instagram" | "whatsapp" | "other";
  capturedAt: string;
  sha256: string;
  itemHash?: string;
  chainHash?: string;
  perceptualHash?: string;
  encryptedBlobKey?: string;
  wrappedItemKey?: string;
  senderCt?: string | null;
  mime?: string;
  isSensitive: boolean;
  notes?: string;
  decryptedContent?: string;
  decryptedSender?: string | null;
  /** Decrypted screenshot, in memory only; shown through a short-lived object URL. */
  decryptedImage?: Blob;
  category?: string;
  severity?: string;
}

export interface Case {
  id: string;
  title: string;
  category: CaseCategory | "ncii" | "live_stream_harassment";
  severity: Severity;
  status: CaseStatus | "triaged" | "escalated" | "resolved";
  createdAt: string;
  updatedAt: string;
  sharedWithAdvocate: boolean;
  aiTriageSummary?: string;
  evidenceCount: number;
  nextSeq?: number;
  genesisHash?: string;
  lastChainHash?: string;
  chainValid?: boolean;
  evidence?: Evidence[];
}

export interface ThreatAnalysisResult {
  severity: Severity;
  score: number;
  category: string;
  indicators: string[];
  recommendedActions: string[];
  urgentWarning?: string;
  reasonCodes?: string[];
  language?: string;
  script?: string;
  needsCare?: boolean;
  abstain?: boolean;
  degraded?: boolean;
  sourcesUsed?: string[];
  explanation?: ExplanationModel;
}

export interface PhotoHashEntry {
  id: string;
  label: string;
  perceptualHash: string;
  sha256: string;
  createdAt: string;
  matchedCount: number;
}

export interface RegistrationReviewItem {
  id: string;
  phoneMasked: string;
  submittedAt: string;
  idDocumentType: "national_id" | "passport" | "kebele_id";
  livenessScore: number;
  status: "pending" | "approved" | "rejected";
  reviewerNotes?: string;
}

export interface ReferralItem {
  id: string;
  caseId: string;
  partnerOrganization: string;
  supportType: "legal" | "psychosocial" | "shelter" | "law_enforcement";
  status: "requested" | "accepted" | "in_progress" | "completed";
  createdAt: string;
}

export interface SubscriptionPlan {
  organizationName: string;
  tier: "community" | "advocate_pro" | "enterprise";
  seatsUsed: number;
  seatsTotal: number;
  activeCasesQuota: number;
  renewsAt: string;
  status: "active" | "trial" | "past_due";
}

export interface TelegramLinkStatus {
  connected: boolean;
  botUsername: string;
  linkedHandleMasked?: string;
  linkedAt?: string;
}

export type CommunityRoomId = "support" | "legal_rights" | "tech_safety";

export interface CommunityRoom {
  id: CommunityRoomId;
  title: string;
  description: string;
}

export interface CommunityAccess {
  rules_version: string;
  rules: string[];
  joined: boolean;
  suspended: boolean;
  rooms: CommunityRoom[];
}

export interface CommunityMessage {
  id: string;
  room_id: CommunityRoomId;
  author_alias: string;
  body: string | null;
  status: "visible" | "deleted" | "removed";
  is_mine: boolean;
  created_at: string;
  expires_at: string;
}

export interface CommunityMemberAction {
  id: string;
  action: "mute" | "block";
  member_alias: string;
}
