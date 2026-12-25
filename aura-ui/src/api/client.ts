import { checkedManagedAppStart, managedAppStartRequest } from "../automation/chatManagedApp";
import type { UIContractResponse, UIErrorEnvelope } from "./contracts";

export interface TaskStep {
  step_id: string;
  capability_id: string;
  operation_id: string;
  tool_name: string;

  risk_level:
    | "minimal"
    | "low"
    | "medium"
    | "high"
    | "critical";

  arguments?: Record<string, unknown>;
  depends_on?: string[];
  max_attempts?: number;
}

export interface TaskRequest {
  task_id: string;
  principal_id: string;
  title: string;
  resource_scope: string;
  steps: TaskStep[];
}

export interface MeetingGoal {
  id: "sum" | "date" | "draft";
  start: number;
  end: number;
  status: "complete" | "waiting" | "blocked" | "failed";
}

export type GoalConstraint = "prohibited" | "conditional" | "priority" | "withdrawn";

export type GoalField = "date" | "time" | "location" | "quantity" | "recipient";

export interface VerifiedCalculation {
  value: string;
  unit: string | null;
  source: "aura-decimal";
  details: string[];
}

export interface DirectiveGoal {
  id: string;
  kind: "calculation" | "draft" | "clarification" | "external" | "review";
  start: number;
  end: number;
  constraints: GoalConstraint[];
  follows: string | null;
  missing: GoalField[];
  calculation: VerifiedCalculation | null;
  calculation_from: string | null;
  linked_calculation: VerifiedCalculation | null;
  duration_unresolved: boolean;
  values: { field: GoalField; value: string; source: "directive" | "follow_up" }[];
}

export interface EditableMeetingDraft {
  revision: string;
  date: string;
  minutes: string;
  body: string;
}

export type MeetingRevisionField = "date" | "body" | "amounts";

export function reviseMeetingDraft(revision: string, field: MeetingRevisionField, value: string) {
  return request<{ reply: string; editable: EditableMeetingDraft | null; sent: false }>(
    "/api/assistant/meeting-draft/revise",
    { method: "POST", body: JSON.stringify({ revision, field, value }) },
  );
}

export interface UnsentCorrespondence {
  channel: "email" | "message";
  subject: string | null;
  body: string;
  sent: false;
}

export interface GeneratedPlan {
  resource_scope: string;
  steps: TaskStep[];
  correspondence?: { reply: string; draft: UnsentCorrespondence | null };
  review?: {
    goals: DirectiveGoal[];
    authorization_granted: false;
    continuation: string | null;
    prompt: { goal_id: string; field: GoalField; question: string } | null;
    notice: string | null;
  };
  meeting?: {
    reply: string;
    continuation: string | null;
    draft: string | null;
    minutes: string | null;
    editable: EditableMeetingDraft | null;
    goals: MeetingGoal[];
    sent: false;
  };
}

export interface TaskStepResult {
  step_id: string;
  state: string;
  attempts: number;
  reason: string;
  approval_id?: string | null;
  result?: unknown;
}

export interface ResearchSource {
  source_ref: string;
  url: string;
  host: string;
  title: string;
  excerpt: string;
  published_on: string | null;
  untrusted: true;
  page_retrieved: false;
  source_verified: false;
}

export interface ResearchComparison {
  source_count: number;
  status: "reported_differences" | "no_comparable_difference_verified";
  differences: {
    subject: string; metric: string; scope: string; unit: string;
    reports: { source_ref: string; host: string; value: string; published_on: string }[];
  }[];
  facts_verified: false;
}

export interface EditableResearchReport {
  text: string;
  sections: { topic: string; status: "sources" | "no_sources" | "not_completed"; source_refs: string[] }[];
  complete: boolean;
  facts_verified: false;
}

export type ResearchExportFormat = "markdown" | "csv" | "docx" | "html";

export async function exportChatResearch(format: ResearchExportFormat, report: string, sources: ResearchSource[]) {
  const response = await fetch(`${API_BASE}/api/research/chat-export`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      format, report,
      sources: sources.slice(0, 10).map(source => ({
        title: source.title, url: source.url, snippet: source.excerpt, published_at: source.published_on,
      })),
    }),
  });
  if (!response.ok) throw new Error(`Araştırma dosyası oluşturulamadı (HTTP ${response.status}).`);
  return response.blob();
}

export interface TaskResponse {
  task_id: string;
  plan_id: string;
  state: string;
  steps: TaskStepResult[];
  research_sources?: ResearchSource[];
  research_comparison?: ResearchComparison;
  research_report?: EditableResearchReport;
}

export interface HealthComponent {
  status: string;
  error?: string;
}

export interface HealthResponse {
  status: string;
  components: Record<string, HealthComponent>;
}

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";

function localizeApiMessage(code: string, message: string): string {
  const known: Record<string, string> = {
    stt_dependency_unavailable: "Yerel ses tanıma bağımlılığı bulunamadı. Core Python ortamını ve kurulumunu kontrol edin.",
    stt_model_load_failed: "Ses tanıma modeli yüklenemedi. AURA_STT_MODEL ayarını ve kullanılabilir belleği kontrol edin.",
    stt_transcription_failed: "Ses çözümlenemedi. Kayıt biçimini, ses düzeyini ve Core günlüklerini kontrol edin.",
    stt_internal_error: "Yerel ses tanıma sırasında beklenmeyen bir hata oluştu.",
    validation_error: "İstek doğrulanamadı. Girilen bilgileri kontrol edin.",
    unauthorized: "Bu işlem için kimlik doğrulaması gerekiyor.",
    forbidden: "Bu işlem için izniniz yok.",
    not_found: "İstenen kaynak bulunamadı.",
    conflict: "İşlem mevcut durumla çakışıyor.",
    rate_limited: "Çok fazla istek gönderildi. Biraz bekleyip yeniden deneyin.",
    provider_unavailable: "Yapılandırılmış hizmet şu anda kullanılamıyor.",
    provider_invalid_response: "Hizmet geçersiz bir yanıt döndürdü.",
    internal_error: "Core içinde beklenmeyen bir hata oluştu.",
    http_error: "İstek tamamlanamadı.",
  };
  if (known[code]) return known[code];
  const safeFallbacks: Array<[RegExp, string]> = [
    [/microphone|audio capture/i, "Mikrofon veya ses kaydı hatası oluştu."],
    [/transcrib|speech.to.text/i, "Ses metne dönüştürülemedi."],
    [/model.*initializ|model.*load/i, "Ses tanıma modeli yüklenemedi."],
    [/request validation failed/i, "İstek doğrulanamadı."],
    [/internal server error/i, "Sunucu içinde beklenmeyen bir hata oluştu."],
  ];
  return safeFallbacks.find(([pattern]) => pattern.test(message))?.[1] ?? "İstek başarısız oldu. Ayrıntılar için Core günlüklerini denetleyin.";
}

export class AuraApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryable: boolean;
  readonly requestId: string | null;
  readonly details: unknown;

  constructor(
    message: string,
    status: number,
    code = "http_error",
    retryable = status >= 500,
    requestId: string | null = null,
    details: unknown = null,
  ) {
    super(message);
    this.name = "AuraApiError";
    this.status = status;
    this.code = code;
    this.retryable = retryable;
    this.requestId = requestId;
    this.details = details;
  }
}

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const response = await fetch(
    `${API_BASE}${path}`,
    {
      ...init,
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
    },
  );

  if (!response.ok) {
    let envelope: Partial<UIErrorEnvelope> = {};
    try {
      envelope = (await response.json()) as Partial<UIErrorEnvelope>;
    } catch {
      // Non-JSON responses still produce a typed HTTP error.
    }

    const apiError = envelope.error;
    const legacyDetail =
      typeof envelope.detail === "string" ? envelope.detail : undefined;
    throw new AuraApiError(
      localizeApiMessage(apiError?.code ?? "http_error", apiError?.message ?? legacyDetail ?? `API request failed: ${response.status}`),
      response.status,
      apiError?.code ?? "http_error",
      apiError?.retryable ?? response.status >= 500,
      apiError?.request_id ?? response.headers.get("X-Request-ID"),
      apiError?.details ?? envelope.detail ?? null,
    );
  }

  return response.json() as Promise<T>;
}

/** Discover supported UI contract features without binding to a model/provider. */
export function getUIContract(): Promise<UIContractResponse> {
  return request<UIContractResponse>("/api/ui/v1/contract");
}

export function generateTaskPlan(
  directive: string,
  meetingContinuation?: string,
  reviewContinuation?: string,
): Promise<GeneratedPlan> {
  return request<GeneratedPlan>(
    "/api/tasks/plan",
    {
      method: "POST",
      body: JSON.stringify({
        directive,
        meeting_continuation: meetingContinuation,
        review_continuation: reviewContinuation,
      }),
    },
  );
}

export function createTask(
  body: TaskRequest,
): Promise<TaskResponse> {
  return request<TaskResponse>(
    "/api/tasks",
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );
}

export function getTask(
  taskId: string,
): Promise<TaskResponse> {
  return request<TaskResponse>(
    `/api/tasks/${encodeURIComponent(taskId)}`,
  );
}

export function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>(
    "/api/health",
  );
}

export async function getWebSocketTicket(): Promise<{
  ticket: string;
  expires_at: number;
}> {
  return request<{
    ticket: string;
    expires_at: number;
  }>("/api/ws/ticket", {
    method: "POST",
  });
}
export interface AssistantRespondRequest {
  message: string;
  research_output?: unknown;
}

export interface OwnerPreference {
  topic: string;
  value: string | null;
  revision: number;
  deleted: boolean;
}

export function listOwnerPreferences(signal?: AbortSignal): Promise<OwnerPreference[]> {
  return request("/api/memory/preferences", { signal });
}

export function saveOwnerPreference(topic: string, value: string, revision: number): Promise<OwnerPreference> {
  return request("/api/memory/preference", {
    method: "PUT",
    body: JSON.stringify({ topic, value, expected_revision: revision }),
  });
}

export function forgetOwnerPreference(topic: string, revision: number): Promise<OwnerPreference> {
  return request(`/api/memory/preference/${encodeURIComponent(topic)}`, {
    method: "DELETE",
    body: JSON.stringify({ expected_revision: revision }),
  });
}

export interface ChatEvidence {
  user_message: "user_statement";
  research: "unverified_reference" | null;
  task: "pending" | "running" | "succeeded" | "failed" | "cancelled" | "unknown" | null;
  reply: "model_inference" | "verified_task_status";
  external_delivery_verified: false;
}

export interface AssistantRespondResponse {
  assistant_reply: string;
  model: string;
  degraded: boolean;
  evidence?: ChatEvidence;
}

export function respondAsAssistant(
  message: string,
  researchOutput?: unknown,
  history: Array<{ role: "user" | "assistant"; content: string }> = [],
  signal?: AbortSignal,
  taskEvidenceId?: string,
): Promise<AssistantRespondResponse> {
  return request<AssistantRespondResponse>(
    "/api/assistant/respond",
    {
      method: "POST",
      body: JSON.stringify({
        message,
        research_output: researchOutput ?? null,
        history,
        task_evidence_id: taskEvidenceId,
      }),
      signal,
    },
  );
}

export class AssistantStreamError extends Error {
  readonly kind: "connection" | "protocol" | "provider" | "length";
  readonly degraded: boolean;
  constructor(kind: AssistantStreamError["kind"], message: string, degraded = false) {
    super(message);
    this.kind = kind;
    this.degraded = degraded;
  }
}

export async function streamAssistantResponse(
  message: string,
  options: {
    researchOutput?: unknown;
    taskEvidenceId?: string;
    history?: Array<{ role: "user" | "assistant"; content: string }>;
    signal: AbortSignal;
    onDelta: (text: string) => void;
    onWaiting?: () => void;
  },
): Promise<{ text: string; evidence?: ChatEvidence }> {
  const { signal, onDelta, onWaiting } = options;
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  let committed = false;
  const malformed = () => new AssistantStreamError("protocol", "AURA yanıtı doğrulanamadı; geçmişe eklenmedi.");
  try {
    const response = await fetch(`${API_BASE}/api/assistant/respond/stream`, {
      method: "POST",
      credentials: "same-origin",
      headers: { Accept: "application/x-ndjson", "Content-Type": "application/json" },
      body: JSON.stringify({ message, research_output: options.researchOutput ?? null,
        history: options.history ?? [], task_evidence_id: options.taskEvidenceId }),
      signal,
    });
    if (!response.ok) {
      await response.body?.cancel().catch(() => undefined);
      throw new AssistantStreamError("provider", `AURA yanıt veremedi (HTTP ${response.status}).`, response.status === 503);
    }
    reader = response.body?.getReader();
    if (!reader || !response.headers.get("content-type")?.startsWith("application/x-ndjson")) throw malformed();
    const decoder = new TextDecoder("utf-8", { fatal: true });
    let buffered = "";
    let text = "";
    let evidence: ChatEvidence | undefined;
    let terminal = false;
    function consume(line: string) {
      if (!line.trim()) return;
      signal.throwIfAborted();
      if (terminal || line.length > 70000) throw malformed();
      let event: Record<string, unknown>;
      try { event = JSON.parse(line); } catch { throw malformed(); }
      if (!event || typeof event !== "object" || Array.isArray(event)) throw malformed();
      if (typeof event.error === "string") {
        throw new AssistantStreamError("provider",
          event.error === "output_contract_failed" ? "Yanıt istenen biçime uymadı; geçmişe eklenmedi."
            : "Yerel modelin yanıtı kesildi; yeniden deneyebilirsin.",
          event.error === "ollama_unavailable");
      }
      if (event.done === true && !("delta" in event)) {
        if (event.finish_reason === "length") {
          throw new AssistantStreamError("length", "Yanıt uzunluk sınırında kesildi; geçmişe eklenmedi.");
        }
        if (event.finish_reason !== "stop" || !text.trim() ||
            typeof event.model !== "string" || !event.model.trim()) throw malformed();
        evidence = event.evidence as ChatEvidence | undefined;
        terminal = true;
        return;
      }
      if (event.status === "waiting" && !("delta" in event) && !("done" in event)) {
        onWaiting?.();
      } else if (typeof event.delta === "string" && !("done" in event) && !("status" in event)) {
        text += event.delta;
        if (text.length > 24000) throw malformed();
        if (event.delta) onDelta(event.delta);
      } else {
        throw malformed();
      }
    }
    while (true) {
      const { value, done } = await reader.read();
      signal.throwIfAborted();
      try { buffered += decoder.decode(value, { stream: !done }); } catch { throw malformed(); }
      const lines = buffered.split("\n");
      buffered = lines.pop() ?? "";
      if (buffered.length > 70000) throw malformed();
      for (const line of lines) consume(line);
      if (done) {
        if (buffered.trim()) consume(buffered);
        break;
      }
    }
    if (!terminal) throw new AssistantStreamError("connection", "Bağlantı yanıt tamamlanmadan kesildi.");
    committed = true;
    return { text, evidence };
  } catch (error) {
    signal.throwIfAborted();
    if (error instanceof AssistantStreamError) throw error;
    throw new AssistantStreamError("connection", "AURA bağlantısı kesildi. Yeniden bağlandıktan sonra isteğini tekrar gönderebilirsin.");
  } finally {
    if (!committed) void reader?.cancel().catch(() => undefined);
    reader?.releaseLock();
  }
}

export function synthesizeLocalSpeech(text: string, signal?: AbortSignal): Promise<{
  mime_type: string;
  audio_base64: string;
}> {
  return request("/api/speech/synthesize", { method: "POST", signal, body: JSON.stringify({ text }) });
}


export interface SpeechTranscriptionResponse {
  text: string;
  language: string;
}

/** Send microphone audio to AURA's local faster-whisper endpoint. */
export async function transcribeLocalAudio(blob: Blob, signal?: AbortSignal): Promise<SpeechTranscriptionResponse> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  const chunkSize = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
  }
  return request<SpeechTranscriptionResponse>("/api/speech/transcribe", {
    method: "POST", signal, cache: "no-store", redirect: "error",
    body: JSON.stringify({
      audio_base64: btoa(binary),
      mime_type: blob.type || "audio/webm",
      language: "tr",
    }),
  });
}

export interface VectorMemoryItem {
  memory_id?: string;
  content?: string;
  relevance_score?: number;
  tags?: string[];
  principal_id?: string;
}

export function writeVectorMemory(body: {
  principal_id: string;
  content: string;
  tags?: string[];
}): Promise<{ memory_id: string; principal_id: string; stored: boolean; trust: string }> {
  return request("/api/memory/vector", { method: "POST", body: JSON.stringify(body) });
}

export function recallVectorMemory(body: {
  principal_id: string;
  query: string;
  limit?: number;
}): Promise<{ items: VectorMemoryItem[]; count: number; trust: string }> {
  return request("/api/memory/vector/recall", { method: "POST", body: JSON.stringify(body) });
}

export function analyzeLocalVision(body: {
  image_base64: string;
  prompt: string;
}): Promise<{ model: string; analysis: string; provider: string; cloud_used: boolean }> {
  return request("/api/vision/analyze", { method: "POST", body: JSON.stringify(body) });
}

export function analyzeSelectedObjects(image_base64: string, signal: AbortSignal): Promise<{
  objects: { label: string; certainty: "unverified" }[];
  limited_categories: true; cloud_used: false; safe_for_automated_input: false;
}> {
  if (API_BASE || window.location.protocol !== "http:" || window.location.hostname !== "127.0.0.1"
      || window.top !== window || !window.isSecureContext) {
    throw new Error("Nesne analizi yalnız güvenli yerel AURA oturumunda kullanılabilir.");
  }
  return request("/api/vision/selected-objects", {
    method: "POST", cache: "no-store", redirect: "error", signal,
    body: JSON.stringify({ image_base64, confirmed: true }),
  });
}

export type LocalOcrRegion = { text: string; x: number; y: number; width: number; height: number };
export type LocalOcrResult = {
  text: string; language: string; trust: string; cloud_used: false;
  image_sha256: string; regions?: LocalOcrRegion[];
};

export async function readSelectedLocalPng(body: {
  image_base64: string;
  language: "tur" | "eng" | "eng+tur";
  confirmed: true;
  include_regions?: true;
}, signal?: AbortSignal): Promise<LocalOcrResult> {
  // OCR uses only the same-origin loopback UI proxy, never a custom API origin.
  if (API_BASE || window.location.protocol !== "http:" || window.location.hostname !== "127.0.0.1") {
    throw new Error("Yerel OCR yalnızca AURA’nın 127.0.0.1 arayüzünde kullanılabilir.");
  }
  try {
    return await request("/api/vision/ocr", {
      method: "POST", cache: "no-store", redirect: "error", signal, body: JSON.stringify(body),
    });
  } catch (error) {
    if (error instanceof AuraApiError && error.status === 503 &&
        error.details === "ocr_turkish_data_unavailable") {
      throw new Error("Türkçe OCR dil paketi (tur.traineddata) eksik veya okunamıyor. İngilizceye otomatik geçilmedi.");
    }
    throw error;
  }
}

export function synthesizeToolProposal(body: {
  problem: string;
  capability_context?: string;
}): Promise<Record<string, unknown>> {
  return request("/api/tools/synthesize", { method: "POST", body: JSON.stringify(body) });
}

export function observePrefetchPattern(body: {
  principal_id: string;
  event_key: string;
  capability_id: string;
  hour_local: number;
}): Promise<{ proposal: Record<string, unknown>; execution_performed: boolean }> {
  return request("/api/prefetch/observe", { method: "POST", body: JSON.stringify(body) });
}

export function getPrefetchProposals(principalId: string, limit = 20): Promise<{ items: Record<string, unknown>[]; count: number }> {
  return request("/api/prefetch/proposals?principal_id=" + encodeURIComponent(principalId) + "&limit=" + limit);
}


export interface CenterFeature {
  id: number;
  name: string;
  category: string;
  phase: number;
  status: "source_complete_bounded_v1";
  runtime_status: "metadata_only" | "mcp_registered";
  mcp_capability_ids: string[];
}

export interface CenterTool {
  capability_id: string;
  tool_name: string;
  provider_id: string;
  risk_level: "low" | "medium" | "high" | "critical";
  category: string;
  gateway_registered: boolean;
  authorization: "required_at_dispatch";
}

export interface CapabilityCenterResponse {
  schema: "aura.capability-center.v1";
  feature_count: number;
  features: CenterFeature[];
  tools: CenterTool[];
  policy: string;
}

export interface CenterInvocationResult {
  status: "executed" | "denied" | "approval_required";
  result: unknown;
  approval_id: string | null;
  reason: string;
}

/** Source index and actual live MCP registrations, never an authorization claim. */
export function getCapabilityCenter(): Promise<CapabilityCenterResponse> {
  return request<CapabilityCenterResponse>("/api/capabilities/center");
}

/** Exact server-owned tool binding through the existing Kernel MCP Gateway. */
export function invokeCapabilityTool(body: {
  capability_id: string;
  resource_scope: string;
  arguments: Record<string, unknown>;
  approval_id?: string;
}): Promise<CenterInvocationResult> {
  return request<CenterInvocationResult>("/api/capabilities/center/invoke", {
    method: "POST",
    body: JSON.stringify(body),
  });
}


export interface DiscoveryProposal {
  proposal_id: string;
  stars: number | null;
  package_status?: string | null;
  source_sha256?: string | null;
  package_error?: string | null;
  stage_attempts?: number;
  repository: string;
  url: string;
  description: string;
  license: string;
  capability_hint: string;
  status: "pending_owner_review";
  created_at: number;
}
export interface DiscoveryResult {
  items: DiscoveryProposal[];
  proposal_count: number;
  new_count?: number;
  partial?: boolean;
  successful_queries?: number;
  failed_queries?: Array<{ query: string; reason: string }>;
  staging_attempted?: number;
  staged_count?: number;
  verified_count?: number;
  staging_rejected?: Array<{ repository: string; reason: string }>;
  static_ready_count?: number;
  mode: "review_only";
  owner_review_url?: string;
  activation_performed?: boolean;
}
export function getDiscoveryProposals(): Promise<DiscoveryResult> {
  return request("/api/evolution/discovery", { method: "GET", cache: "no-store" });
}
export async function runSelfDiscovery(): Promise<DiscoveryResult> {
  try {
    return await request("/api/evolution/discovery/run", { method: "POST", body: "{}" });
  } catch (error) {
    // The generic API error localizer masks FastAPI's rate-limit/offline
    // detail. Discovery is a read-only action: show the bounded server cause.
    if (error instanceof AuraApiError && typeof error.details === "string") {
      throw new Error("GitHub keşfi başarısız: " + error.details.slice(0, 180));
    }
    throw error;
  }
}

export interface StaticEvolutionPackage {
  repository: string;
  source_sha256: string;
  license: string;
  entrypoint_hint: string;
  status: "READY_FOR_OWNER_REVIEW";
  sandbox_attested: false;
  activation_performed: false;
}

export function getVerifiedEvolutionPackages(): Promise<{
  items: StaticEvolutionPackage[];
  ready_count: number;
  activation_performed: false;
}> {
  return request("/api/evolution/discovery/verified", { method: "GET", cache: "no-store" });
}


export interface ContinuousEvolutionStatus {
  state: "RUNNING" | "IDLE";
  attestor_health?: {
    state: "UNKNOWN" | "STARTING" | "SCANNING" | "IDLE" | "ERROR" | "STOPPED" | "STALE" | "DEGRADED";
    heartbeat: number;
    last_success: number;
    last_renewal: number;
    last_error: string;
  };
  active_sources: string[];
  scanned_candidates: number;
  queued_packages: number;
  active_count: number;
  recent_active: string[];
  active_providers?: Array<{ repository: string; tool_count: number }>;
  proposal_count: number;
  static_ready_count: number;
  cycles: number;
  last_run: number;
  last_error: string;
  last_summary: { new_count?: number; staged_count?: number; failed_sources?: number };
  owner_delegation_required: true;
  independent_attestation_required: true;
  gateway_required: true;
}

export function getContinuousEvolutionStatus(): Promise<ContinuousEvolutionStatus> {
  return request("/api/evolution/continuous/status", { method: "GET", cache: "no-store" });
}

export function setContinuousEvolution(enabled: boolean): Promise<ContinuousEvolutionStatus> {
  return request("/api/evolution/continuous/" + (enabled ? "start" : "stop"), {
    method: "POST", body: "{}", credentials: "same-origin",
  });
}

export interface SelfPatchReview {
  draft_id: string; path: string; summary: string; state: string; test_plan: string;
  authorization_granted: false; execution_performed: false; tests_passed: false;
}
export async function getSelfPatches(): Promise<{ items: SelfPatchReview[] }> {
  const value = await request<{ items: SelfPatchReview[]; authorization_granted: boolean; execution_performed: boolean }>("/api/evolution/self-patches", { cache: "no-store" });
  if (value.authorization_granted !== false || value.execution_performed !== false || !Array.isArray(value.items)) throw new Error("Invalid review-only response");
  return { items: value.items.filter(p => p.authorization_granted === false && p.execution_performed === false && p.tests_passed === false) };
}

export function allowChatManagedApps(): boolean {
  return !API_BASE && typeof window !== "undefined" && window.isSecureContext && window.top === window
    && window.location.protocol === "http:" && window.location.hostname === "127.0.0.1";
}

export async function chatStartManagedApplication(appId: string, approval: string | null, signal: AbortSignal) {
  if (!allowChatManagedApps()) throw new Error("Uygulama açma yalnızca yerel AURA oturumunda kullanılabilir.");
  const operation = managedAppStartRequest(appId, approval);
  const response = await request<unknown>(operation.path, {
    method: "POST", cache: "no-store", redirect: "error", signal, body: JSON.stringify(operation.body),
  });
  return checkedManagedAppStart(response, appId, approval);
}

export interface HomeInventoryEntry {
  device_id: string;
  category: "light" | "switch" | "sensor" | "climate" | "other";
  available: boolean;
}

export function readConnectedHome(signal: AbortSignal) {
  if (!allowChatManagedApps()) throw new Error("Ev envanteri yalnız yerel AURA oturumunda kullanılabilir.");
  return request<{ devices: HomeInventoryEntry[]; read_only: true }>("/api/runtime/connected-home", {
    cache: "no-store", redirect: "error", signal,
  });
}

export function readConnectedHomeState(deviceId: string, signal: AbortSignal) {
  if (!allowChatManagedApps() || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/.test(deviceId)) {
    throw new Error("Yerel ve geçerli cihaz kimliği gerekli.");
  }
  return request<{ device_id: string; state: string; sampled_at: string; read_only: true }>(
    "/api/runtime/connected-home/" + encodeURIComponent(deviceId) + "/state",
    { cache: "no-store", redirect: "error", signal },
  );
}

export interface ParametricPrototype {
  shape: "kutu" | "silindir";
  parameters_mm: Record<string, number>;
  material: "ahşap" | "plastik" | "metal" | "mat";
  display_color: string;
  vertices_mm: [number, number, number][];
  triangles: [number, number, number][];
  physically_validated: false;
  manufacturing_approved: false;
}

export function previewParametricObject(command: string, signal: AbortSignal) {
  if (!allowChatManagedApps()) throw new Error("Parametrik önizleme yalnız yerel AURA oturumunda kullanılabilir.");
  return request<ParametricPrototype>("/api/runtime/prototype-object", {
    method: "POST", cache: "no-store", redirect: "error", signal, body: JSON.stringify({ command }),
  });
}

export function reviseParametricObject(current: ParametricPrototype, command: string, signal: AbortSignal) {
  if (!allowChatManagedApps()) throw new Error("Parametrik düzenleme yalnız yerel AURA oturumunda kullanılabilir.");
  const { shape, parameters_mm, material } = current;
  return request<
    | { status: "needs_amount"; field: string; current_mm: number; message: string }
    | { status: "updated"; field: string; before_mm: number; after_mm: number; model: ParametricPrototype }
  >("/api/runtime/prototype-object/revise", {
    method: "POST", cache: "no-store", redirect: "error", signal,
    body: JSON.stringify({ shape, parameters_mm, material, command }),
  });
}

export interface PrototypeSpringInputs {
  mass_kg: number;
  stiffness_n_per_m: number;
  damping_n_s_per_m: number;
  displacement_mm: number;
}
export interface PrototypeReportResult {
  geometry: { method: "parametric_mesh"; analytic_volume_mm3: number; mesh_volume_mm3: number; triangles: number };
  simulation: { origin: "computed_numeric_no_model"; model: string; integrator: string; steps: number;
    time_step_seconds: number; hardware_verified: false; numerical_convergence_verified: false;
    samples: { time_seconds: number; displacement_m: number; velocity_m_s: number; mechanical_energy_j: number }[];
  };
  physical_validation: false; language_model_used: false;
}
export function generatePrototypeReport(current: ParametricPrototype, spring: PrototypeSpringInputs, signal: AbortSignal) {
  if (!allowChatManagedApps()) throw new Error("Teknik rapor yalnız yerel AURA oturumunda kullanılabilir.");
  const { shape, parameters_mm, material } = current;
  return request<PrototypeReportResult>("/api/runtime/prototype-object/report", {
    method: "POST", cache: "no-store", redirect: "error", signal,
    body: JSON.stringify({ shape, parameters_mm, material, spring }),
  });
}

export interface PendingApproval {
  approval_id: string; principal_id: string; capability_id: string; operation_id: string;
  resource_scope: string; status: string; version: number;
}
export function getPendingApprovals(): Promise<PendingApproval[]> {
  return request("/api/approvals", { cache: "no-store" });
}

export type OfflineImageExample = {
  recipe_id: "grayscale-rgb-v1";
  original: [number, number, number][];
  processed: [number, number, number][];
  input_sha256: string;
  output_sha256: string;
};

export function applyOfflineImageExample(): Promise<OfflineImageExample> {
  return request("/api/evolution/offline-image-example", { method: "POST", cache: "no-store" });
}

export type MemoryReflectionKind =
  | "possible_memory_link"
  | "possible_repeated_lesson"
  | "possible_memory_contradiction";

export interface MemoryReflectionProposal {
  proposal_id: string;
  kind: MemoryReflectionKind;
  source_memory_id?: string;
  target_memory_id?: string;
  evidence_memory_ids?: string[];
  shared_concepts?: string[];
  confidence?: number;
  review_required: true;
  execution_performed: false;
}

export function getMemoryReflectionProposals(signal?: AbortSignal): Promise<{
  mode: "reviewable_suggestions_only" | "disabled";
  items: MemoryReflectionProposal[];
}> {
  return request("/api/background-thinking/proposals?limit=50", {
    method: "GET", cache: "no-store", signal,
  });
}

export function reviewSemanticIntent(text: string, signal?: AbortSignal): Promise<{
  status: "disabled" | "unavailable" | "advisory";
  intent: "agenda" | "system_status" | "scene_view" | "unknown";
}> {
  return request("/api/assistant/intent-review", { method: "POST", cache: "no-store", signal, body: JSON.stringify({ text }) });
}

export function canBenchmarkLocalTts() {
  return !API_BASE && typeof window !== "undefined" && window.top === window && window.isSecureContext
    && window.location.protocol === "http:" && window.location.hostname === "127.0.0.1";
}

export function requestLocalBenchmarkTts(text: string, signal: AbortSignal) {
  if (!canBenchmarkLocalTts()) {
    throw new Error("Ses ölçümü yalnızca yerel AURA oturumunda kullanılabilir.");
  }
  return request<{ mime_type: string; audio_base64: string }>("/api/speech/synthesize", {
    method: "POST", cache: "no-store", redirect: "error", signal, body: JSON.stringify({ text }),
  });
}

export function requestLocalBenchmarkStt(audio: { audio_base64: string; mime_type: "audio/wav" }, signal: AbortSignal) {
  if (!canBenchmarkLocalTts() || audio.mime_type !== "audio/wav" ||
      audio.audio_base64.length < 60 || audio.audio_base64.length > 2_000_000) {
    throw new Error("Konuşma tanıma ölçümü yerel ve sınırlı bir WAV örneği gerektirir.");
  }
  return request<SpeechTranscriptionResponse>("/api/speech/transcribe", {
    method: "POST", cache: "no-store", redirect: "error", signal,
    body: JSON.stringify({ audio_base64: audio.audio_base64, mime_type: "audio/wav", language: "tr", benchmark_local_only: true }),
  });
}

export type VoiceReadiness = {
  full_duplex_available: boolean;
  sherpa_onnx: { enabled: boolean; available: boolean; reason: string };
  tts_readiness: { provider: "piper" | "kokoro" | null; registered: boolean; turkish_config_validated: boolean };
};
export function getVoiceReadiness(signal?: AbortSignal): Promise<VoiceReadiness> {
  return request("/api/speech/health", { cache: "no-store", signal });
}

export function getActivationReadiness(signal?: AbortSignal): Promise<{
  items: Array<{ id: "iot" | "face_review" | "self_patch_review"; status: "off" | "incomplete" | "configured" }>;
  authorization_granted: false;
  activation_performed: false;
}> {
  return request("/api/evolution/activation-readiness", { cache: "no-store", signal });
}

export function getResearchCompletionNotice(signal?: AbortSignal): Promise<{ notice: unknown }> {
  return request("/api/reasoning/completion-notice", { cache: "no-store", signal });
}

export function canWatchLocalDisk() {
  return !API_BASE && typeof window !== "undefined" && window.top === window && window.isSecureContext
    && window.location.protocol === "http:" && window.location.hostname === "127.0.0.1";
}

export async function readLocalDiskBand(signal: AbortSignal): Promise<unknown> {
  if (!canWatchLocalDisk()) throw new Error("Disk uyarısı yalnızca yerel AURA oturumunda kullanılabilir.");
  const body = await request<{ band?: unknown }>("/api/runtime/disk-warning", {
    cache: "no-store", redirect: "error", signal,
  });
  return body?.band;
}

export function canReviewLocalEmail() {
  return !API_BASE && typeof window !== "undefined" && window.top === window && window.isSecureContext
    && window.location.protocol === "http:" && window.location.hostname === "127.0.0.1";
}

export function reviewSelectedEmailFile(file: File, signal: AbortSignal): Promise<{
  subject: string;
  lines: Array<{ line: number; text: string }>;
  has_plain_text: boolean;
  html_omitted: boolean;
  attachments_omitted: boolean;
}> {
  if (!canReviewLocalEmail() || !/\.eml$/i.test(file.name) || !file.size || file.size > 128 * 1024) {
    throw new Error("Yerel AURA oturumunda 128 KiB veya daha küçük bir .eml dosyası seç.");
  }
  return request("/api/mail/selected-file-review", {
    method: "POST", cache: "no-store", redirect: "error", signal, body: file,
    headers: { "Content-Type": "application/octet-stream", "X-Aura-Selected-Email": "1" },
  });
}

export function canCheckLocalModels() {
  return !API_BASE && typeof window !== "undefined" && window.top === window && window.isSecureContext
    && window.location.protocol === "http:" && window.location.hostname === "127.0.0.1";
}

export function checkConfiguredLocalModels(signal: AbortSignal): Promise<unknown> {
  if (!canCheckLocalModels()) throw new Error("Model kontrolü yalnızca yerel AURA oturumunda kullanılabilir.");
  return request("/api/runtime/local-model-readiness", { cache: "no-store", redirect: "error", signal });
}
