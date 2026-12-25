import AstralCore from "./components/AstralCore";
import AstralAtmosphere from "./components/AstralAtmosphere";
import SystemDrawer, { type DrawerSection } from "./components/SystemDrawer";
import "./astral-hud.css";
import DynamicHologram3D, { type VisualizationModelId } from "./components/DynamicHologram3D";
import type { HologramControls } from "./components/DynamicHologram3D";
import { hologramIntentStatus, parseHologramIntent, type HologramAction } from "./components/hologramIntent";
import { isCreativeModel } from "./components/creativeScenes";
import CapabilityWorkbench from "./components/CapabilityWorkbench";
import CapabilityAndToolCenter from "./components/CapabilityAndToolCenter";
import ChatTranscript, { type ChatTurn } from "./components/ChatTranscript";
import ChatDocumentPicker from "./components/ChatDocumentPicker";
import ChatManagedApp from "./components/ChatManagedApp";
import type { ChatDocumentResult } from "./documents/chatDocumentAnalysis";
import EvolutionReviewPanel from "./components/EvolutionReviewPanel";
import SemanticIntentReview from "./components/SemanticIntentReview";
import { parseLocalPanelIntent } from "./components/localPanelIntent";
import OfflinePhotoStudio from "./components/OfflinePhotoStudio";
import LocalDocumentPreview from "./components/LocalDocumentPreview";
import LocalWindowPreview from "./components/LocalWindowPreview";
import SceneCameraPreview from "./components/SceneCameraPreview";
import LocalGlbPreview from "./components/LocalGlbPreview";
import ScheduleDraftPreview from "./components/ScheduleDraftPreview";
import { useDiskWarning } from "./automation/useDiskWarning";
import { useSessionReminder } from "./automation/useSessionReminder";
import LocalCalendarPreview from "./components/LocalCalendarPreview";
import LocalMailReview from "./components/LocalMailReview";
import LocalReplyPreview from "./components/LocalReplyPreview";
import LocalTaskPreview from "./components/LocalTaskPreview";
import OwnerPreferencePanel from "./components/OwnerPreferencePanel";
import DuckingPreview from "./components/DuckingPreview";
import LocalRoutePreview from "./components/LocalRoutePreview";
import LocalModelReadiness from "./components/LocalModelReadiness";
import LocalParallelResearch from "./components/LocalParallelResearch";
import DeviceInventoryPreview from "./components/DeviceInventoryPreview";
import LocalPluginManifest from "./components/LocalPluginManifest";
import LocalPatchReview from "./components/LocalPatchReview";
import DeveloperWorkbench from "./components/DeveloperWorkbench";
import RepeatableWorkflows from "./components/RepeatableWorkflows";
import PersonalKnowledgeHub from "./components/PersonalKnowledgeHub";
import StageCControlPanel from "./components/StageCControlPanel";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

import {
  AuraApiError,
  createTask,
  generateTaskPlan,
  type ChatEvidence,
  getHealth,
  getTask,
  getUIContract,
  runSelfDiscovery,
  getContinuousEvolutionStatus, setContinuousEvolution,
  type ContinuousEvolutionStatus,
  type HealthResponse,
  type TaskStep,
} from "./api/client";
import {
  captureToSessionState,
  operationToSessionState,
  sessionStateLabel,
  type VoiceSessionState,
} from "./voice/sessionState";

import VoiceTranscriptReview from "./components/VoiceTranscriptReview";
import { appendReviewedTranscript, stageVoiceReview, type ReviewedTranscript, type VoiceCaptureSource, type VoiceHudShortcut } from "./voice/reviewTranscript";
import { useSpeechReplay } from "./voice/useSpeechReplay";
import { useAuraVoice } from "./voice/useAuraVoice";
import { PLAYBACK_ACTIVITY_EVENT, PlaybackActivityTracker, voiceVisualState, type PlaybackActivity } from "./voice/voiceVisualState";
import { useContinuousAuraVoice } from "./voice/useContinuousAuraVoice";
import { useFullDuplexAura } from "./voice/useFullDuplexAura";
import FullDuplexPanel from "./FullDuplexPanel";
import AuraJarvisBridge from "./AuraJarvisBridge";
import { useTaskEvents } from "./hooks/useTaskEvents";
import { useEventAnnouncements } from "./voice/useEventAnnouncements";

const projectionMessages: Record<HologramAction, string> = {
  "zoom-in": "3B görünüm yakınlaştırıldı.",
  "zoom-out": "3B görünüm uzaklaştırıldı.",
  "rotate-left": "3B model sola döndürüldü.",
  "rotate-right": "3B model sağa döndürüldü.",
  split: "Sahne parçalarına ayrıldı.", assemble: "Sahne parçaları birleştirildi.",
  reset: "Kamera başlangıç görünümüne döndü.", "pause-animation": "Motor animasyonu duraklatıldı.",
  "resume-animation": "Motor animasyonu devam ediyor.", "show-flow": "Temsili enerji akışı açık.",
  "hide-flow": "Temsili enerji akışı kapalı.",
};

function makeId(): string {
  return crypto.randomUUID?.() ?? `task-${Date.now()}`;
}

function durumMetni(value: string): string {
  const labels: Record<string, string> = {
    ok: "tamam",
    healthy: "sağlıklı",
    ready: "hazır",
    running: "çalışıyor",
    connected: "bağlı",
    configured: "yapılandırıldı",
    unknown: "bilinmiyor",
    not_configured: "yapılandırılmadı",
    disabled: "devre dışı",
    stopped: "durduruldu",
    offline: "çevrimdışı",
    standby: "beklemede",
    queued: "kuyrukta",
    processing: "işleniyor",
    planning: "planlanıyor",
    executing: "yürütülüyor",
    succeeded: "başarılı",
    failed: "başarısız",
    cancelled: "iptal edildi",
    timed_out: "zaman aşımına uğradı",
    awaiting_approval: "onay bekliyor",
    pending_approval: "onay bekliyor",
    error: "hata",
    idle: "boşta",
  };
  return labels[value.toLowerCase()] ?? value;
}

function StatusItem({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  const online = [
    "ok",
    "healthy",
    "ready",
    "running",
    "connected",
  ].includes(value.toLowerCase());

  return (
    <div className="flex items-center justify-between border-b border-cyan-950/60 py-2">
      <span className="text-[9px] tracking-[.18em] text-slate-500">
        {label}
      </span>

      <span className="flex items-center gap-2 text-[9px] uppercase tracking-[.12em] text-cyan-300">
        <span
          className={[
            "h-1.5 w-1.5 rounded-full",
            online
              ? "bg-cyan-300 shadow-[0_0_10px_rgba(103,232,249,.9)]"
              : "bg-amber-400",
          ].join(" ")}
        />
        {value}
      </span>
    </div>
  );
}
/*  */






function ContinuousEvolutionQuickControl() {
  const [status, setStatus] = useState<ContinuousEvolutionStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let mounted = true;
    const refresh = () => {
      void getContinuousEvolutionStatus().then(result => {
        if (mounted) setStatus(result);
      }).catch(() => { if (mounted) setStatus(null); });
    };
    refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => { mounted = false; window.clearInterval(timer); };
  }, []);
  const toggle = async () => {
    if (!status || busy) return;
    setBusy(true);
    try {
      setStatus(await setContinuousEvolution(status.state !== "RUNNING"));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sürekli mod kullanılamıyor");
    } finally {
      setBusy(false);
    }
  };
  return <div className="flex items-center gap-2">
    <button type="button"
      aria-label="Kendini Geliştirme: sürekli MCP yetenek keşfini aç veya kapat"
      aria-pressed={status?.state === "RUNNING"}
      disabled={busy || !status}
      title={error || "Sürekli MCP keşfi; yeni yetenekler Owner izni ve bağımsız attestasyon gerektirir"}
      onClick={() => void toggle()}
      className={"rounded border px-3 py-2 text-[9px] disabled:opacity-50 " +
        (status?.state === "RUNNING" ? "border-cyan-400 text-cyan-200" :
         "border-cyan-950 text-slate-400")}>
      <span className={status?.state === "RUNNING" ? "animate-pulse" : ""}>
        {status?.state === "RUNNING" ? "● " : "○ "}
      </span>
      KENDİNİ GELİŞTİRME
    </button>
    {status && <span role="status" className="text-[9px] tracking-normal text-cyan-400">
      {status.scanned_candidates} taranan · {status.queued_packages} kuyrukta · {status.active_count} aktif
    </span>}
    {error && <span role="alert" className="max-w-36 truncate text-amber-300" title={error}>
      İŞLEM BAŞARISIZ
    </span>}
  </div>;
}

export default function App() {
  const [theme, setTheme] = useState<"system" | "light" | "dark">(() => {
    try {
      const value = window.localStorage.getItem("aura-desktop-theme");
      return value === "light" || value === "dark" ? value : "system";
    } catch { return "system"; }
  });
  const [systemLight, setSystemLight] = useState(() =>
    typeof window !== "undefined" && window.matchMedia("(prefers-color-scheme: light)").matches);
  useEffect(() => {
    const scheme = window.matchMedia("(prefers-color-scheme: light)");
    const change = () => setSystemLight(scheme.matches);
    change();
    scheme.addEventListener("change", change);
    return () => scheme.removeEventListener("change", change);
  }, []);
  useEffect(() => {
    try { window.localStorage.setItem("aura-desktop-theme", theme); } catch { /* presentation stays available */ }
  }, [theme]);
  const activeTheme = theme === "system" ? (systemLight ? "light" : "dark") : theme;

  const localReminder = useSessionReminder();
  const diskWarning = useDiskWarning();
  const [mainView, setMainView] = useState<"capabilities" | "hud">("hud");
  const [drawer, setDrawer] = useState(false);
  const [drawerSection, setDrawerSection] = useState<DrawerSection>("system");
  function showDrawer(section: DrawerSection = "system") { setDrawerSection(section); setDrawer(true); }
  const closeDrawer = useCallback(() => setDrawer(false), []);
  const [speechEnabled, setSpeechEnabled] = useState(true);
  const [llmOffline, setLlmOffline] = useState(false);
  const [audioEnergy, setAudioEnergy] = useState(0);
  const [audioPlaying, setAudioPlaying] = useState(false);
  const [micEnergy, setMicEnergy] = useState(0);
  const executionRef = useRef(false);
  const reviewRef = useRef<{ token: string; directive: string } | null>(null);
  const meetingRef = useRef<{ token: string; directive: string } | null>(null);
  const [chatHistory, setChatHistory] = useState<ChatTurn[]>([]);
  const [showChatTools, setShowChatTools] = useState(false);
  function showDocumentFindings(result: ChatDocumentResult) {
    setChatHistory(current => [...current, {
      id: makeId(), role: "assistant" as const,
      content: result.findings.length
        ? `“${result.query}” için ${result.findings.length} kaynak konumu bulundu.`
        : `“${result.query}” aranan belge bölümünde bulunamadı.`,
      source: "Yerel belge incelemesi",
      localDocument: result,
      localOnly: true,
    }].slice(-40));
  }
  const [assistantHistory, setAssistantHistory] = useState<Array<{role: "user" | "assistant"; content: string}>>([]);
  const activeReplyId = useRef<string | null>(null);
  const [liveReply, setLiveReply] = useState<{ id: string; phase: "connecting" | "waiting" | "delta"; text: string } | null>(null);
  const [streamNotice, setStreamNotice] = useState("");
  const handleAssistantPreview = useCallback((id: string, update: "connecting" | "waiting" | "delta", text = "") => {
    if (activeReplyId.current !== id) return;
    if (update === "delta") setSessionState("responding");
    setLiveReply(current => {
      if (current?.id === id && current.phase === "delta" && update === "waiting") return current;
      return { id, phase: update, text: (current?.id === id ? current.text : "") + text };
    });
  }, []);
  const [assistantTaskEvidenceId, setAssistantTaskEvidenceId] = useState<string>();
  const lastReportedTaskId = useRef<string>();
  const handleAssistantComplete = useCallback((id: string, text: string, evidence?: ChatEvidence) => {
    if (activeReplyId.current !== id) return;
    activeReplyId.current = null;
    setLiveReply(current => current?.id === id ? null : current);
    setLlmOffline(false);
    setChatHistory(current => current.map(turn => turn.id === id ? { ...turn, content: text, evidence } : turn));
  }, []);
  const handleAssistantInterrupted = useCallback((id: string, message: string) => {
    if (activeReplyId.current !== id) return;
    activeReplyId.current = null;
    setLiveReply(current => current?.id === id ? null : current);
    setChatHistory(current => current.filter(turn => turn.id !== id));
    setStreamNotice(message);
  }, []);
  const [researchOutput, setResearchOutput] =
    useState<unknown>(null);

  const [assistantDirective, setAssistantDirective] =
    useState("");

  const [assistantRequestId, setAssistantRequestId] =
    useState(0);

  const [command, setCommand] = useState("");
  const commandInputRef = useRef<HTMLInputElement>(null);
  const [voiceReview, setVoiceReview] = useState<ReviewedTranscript | null>(null);
  const [replayRate, setReplayRate] = useState(1);
  const stageTranscript = useCallback((value: string, source: VoiceCaptureSource) => {
    setVoiceReview(pending => stageVoiceReview(pending, value, source));
  }, []);
  const [hologramTarget, setHologramTarget] = useState("");
  const hologramControls = useRef<HologramControls>(null);
  const [localSceneStatus, setLocalSceneStatus] = useState("");
  const [hologramModelId, setHologramModelId] =
    useState<VisualizationModelId>("procedural-object-v1");
  const [plan, setPlan] = useState<TaskStep[]>([]);
  const [health, setHealth] =
    useState<HealthResponse | null>(null);

  const [systemState, setSystemState] =
    useState<"idle" | "thinking" | "executing">("idle");

  const [taskState, setTaskState] =
    useState("BEKLEMEDE");

  const [taskId, setTaskId] =
    useState<string | null>(null);

  const [error, setError] =
    useState<string | null>(null);

  const [sessionState, setSessionState] =
    useState<VoiceSessionState>("idle");

  const { events, connected: eventsConnected } =
    useTaskEvents(taskId);

  const liveEvents = events.slice(-8).reverse();
  const sources = liveEvents.filter((event) =>
    /source|research|search/i.test(event.event ?? event.type ?? ""),
  );
  const approvals = liveEvents.filter((event) =>
    /approval|permission|authoriz/i.test(event.event ?? event.type ?? ""),
  );

  const [telemetry, setTelemetry] =
    useState<string[]>([]);

  const voice = useAuraVoice((directive) => stageTranscript(directive, "microphone"));
  const continuousVoice = useContinuousAuraVoice((directive) => stageTranscript(directive, "continuous"));

  const fullDuplex = useFullDuplexAura(
    (directive) => stageTranscript(directive, "full-duplex"),
    (status) => {
      if (status === "speaking") setSessionState("speaking");
      else if (status === "listening") setSessionState(current => current === "processing" || current === "responding" || current === "awaiting_approval" ? current : "listening");
      else if (status === "idle") setSessionState("idle");
      else if (status === "error") setSessionState("error");
    },
  );

  const handleVoiceStatus = useCallback((
    status: "processing" | "ready" | "speaking" | "speech-error" | "error",
    errorMessage?: string,
    degraded?: boolean,
  ) => {
    if (status === "speech-error") {
      setSessionState("idle");
      setSystemState("idle");
      setTaskState("YANIT HAZIR");
      setStreamNotice(errorMessage ?? "Seslendirilemedi. Yazılı yanıt duruyor.");
      return;
    }
    if (status === "error") setLlmOffline(Boolean(degraded));
    if (status === "speaking") setLlmOffline(false);
    setSessionState(status === "ready" ? "idle" : status);
    if (status === "ready") {
      setSystemState("idle");
      setTaskState("HAZIR");
      setError(null);
      pushTelemetry("ASİSTAN OTURUMU HAZIR");
    }
    if (status === "error") {
      // A successful task can still fail while generating or playing its answer.
      // Keep the task summary and lifecycle state consistent with that failure.
      setTaskState("ERROR");
      setSystemState("idle");
      setSessionState("error");
      setStreamNotice(errorMessage ?? "AURA yanıtı tamamlanamadı.");
      pushTelemetry("ASİSTAN YANITI BAŞARISIZ");
    }
  }, []);

  useEffect(() => {
    const playback = new PlaybackActivityTracker();
    const update = (event: Event) => setAudioEnergy(Number((event as CustomEvent<number>).detail) || 0);
    const activity = (event: Event) => {
      const active = playback.update((event as CustomEvent<PlaybackActivity>).detail);
      setAudioPlaying(active);
      if (!active) setAudioEnergy(0);
    };
    window.addEventListener("aura:audio-energy", update);
    window.addEventListener(PLAYBACK_ACTIVITY_EVENT, activity);
    return () => {
      window.removeEventListener("aura:audio-energy", update);
      window.removeEventListener(PLAYBACK_ACTIVITY_EVENT, activity);
    };
  }, []);
  useEffect(() => {
    if (!continuousVoice.active && !fullDuplex.active) {
      setMicEnergy(0);
      return;
    }
    const timer = window.setInterval(() => setMicEnergy(Math.max(
      continuousVoice.active ? continuousVoice.amplitudeRef.current : 0,
      fullDuplex.active ? fullDuplex.amplitudeRef.current : 0,
    )), 70);
    return () => clearInterval(timer);
  }, [continuousVoice.active, fullDuplex.active, continuousVoice.amplitudeRef, fullDuplex.amplitudeRef]);
  const captureSessionState = captureToSessionState(voice.state);
  const visibleSessionState =
    captureSessionState === "listening" ||
    (captureSessionState === "processing" && sessionState === "idle") ||
    (captureSessionState === "error" && sessionState === "idle")
      ? captureSessionState
      : fullDuplex.speaking ? "speaking" : (continuousVoice.active || fullDuplex.active) && sessionState === "idle" ? "listening" : sessionState;

  const sessionBusy =
    visibleSessionState === "processing" ||
    visibleSessionState === "responding" ||
    visibleSessionState === "speaking" ||
    visibleSessionState === "awaiting_approval";

  useEffect(() => {
    if (systemState !== "idle" || sessionBusy) {
      continuousVoice.stop();
    }
  }, [systemState, sessionBusy, continuousVoice.stop]);

  useEffect(() => {
    let mounted = true;

    const refresh = async () => {
      try {
        const result = await getHealth();

        if (mounted) {
          setHealth(result);
        }
      } catch {
        if (mounted) {
          setHealth(null);
        }
      }
    };

    void refresh();

    void getUIContract().then((contract) => {
      if (mounted) {
        setTelemetry((current) => [
          `ARAYÜZ SÖZLEŞMESİ v${contract.contract_version} HAZIR`,
          ...current,
        ].slice(0, 8));
      }
    }).catch((cause: unknown) => {
      if (mounted) {
        const message = cause instanceof AuraApiError
          ? `${cause.message}${cause.requestId ? ` (istek kimliği: ${cause.requestId})` : ""}`
          : "Arayüz-Core sözleşmesi alınamadı.";
        setError(message);
        setSessionState("error");
      }
    });

    const timer = window.setInterval(
      () => void refresh(),
      5000,
    );

    return () => {
      mounted = false;
      window.clearInterval(timer);
    };
  }, []);

  function pushTelemetry(message: string) {
    setTelemetry((current) => [
      message,
      ...current,
    ].slice(0, 8));
  }

  async function executeDirective(
    directive: string,
  ) {
    const text = directive.trim();

    if (!text || executionRef.current || sessionBusy || systemState !== "idle") return;
    executionRef.current = true;
    setStreamNotice("");
    setAssistantTaskEvidenceId(/^(?:(?:bu|son)\s+)?görev(?:in)?\s+(?:durumu|tamamlandı|başarılı|bitti|bitmiş)/i.test(text)
      ? lastReportedTaskId.current : undefined);
    setLocalSceneStatus("");
    setHologramTarget("");
    setAssistantHistory(chatHistory.filter((turn) =>
      turn.id !== activeReplyId.current && !turn.localOnly && (turn.role === "user" || turn.role === "assistant") && turn.content.trim()
    ).slice(-8).map((turn) => ({ role: turn.role as "user" | "assistant", content: turn.content.slice(0, 4000) })));
    setChatHistory((current) => [
      ...current.map(turn => turn.activeGoalId ? { ...turn, activeGoalId: undefined } : turn),
      { id: makeId(), role: "user" as const, content: text },
    ].slice(-40));
    setError(null);
    setSessionState("processing");
    setSystemState("thinking");
    setTaskState("PLANLANIYOR");

    pushTelemetry(
      `DİREKTİF ALINDI: ${text}`,
    );

    try {
      const waiting = meetingRef.current;
      const activeReview = reviewRef.current;
      let generated = await generateTaskPlan(text, waiting?.token, activeReview?.token);
      if (generated.meeting) {
        const meeting = generated.meeting;
        const originalDirective = waiting?.directive ?? text;
        meetingRef.current = meeting.continuation
          ? { token: meeting.continuation, directive: originalDirective }
          : null;
        setPlan([]);
        setTaskId(null);
        setResearchOutput(null);
        setChatHistory((current) => [...current, {
          id: makeId(),
          role: "assistant" as const,
          content: meeting.reply,
          source: "AURA Core · yerel toplantı akışı",
          meetingDraft: meeting.draft ?? undefined,
          meetingMinutes: meeting.minutes ?? undefined,
          editableMeeting: meeting.editable ?? undefined,
          meetingGoals: meeting.goals.map(goal => ({
            ...goal,
            source: Array.from(originalDirective).slice(goal.start, goal.end).join(""),
          })),
        }].slice(-40));
        setSessionState("idle");
        setSystemState("idle");
        setTaskState(meeting.continuation ? "TARİH BEKLENİYOR" : "HAZIR");
        return;
      }
      if (generated.correspondence) {
        const { reply, draft } = generated.correspondence;
        setPlan([]);
        setTaskId(null);
        setResearchOutput(null);
        setChatHistory(current => [...current, {
          id: makeId(),
          role: "assistant" as const,
          content: reply,
          source: "AURA Core · gönderilmemiş taslak",
          correspondence: draft ?? undefined,
        }].slice(-40));
        setSessionState("idle");
        setSystemState("idle");
        setTaskState(draft ? "TASLAK HAZIR" : "İZİN YOK");
        return;
      }
      if (generated.review) {
        const review = generated.review;
        const originalDirective = activeReview?.directive ?? text;
        const source = Array.from(originalDirective);
        reviewRef.current = review.continuation ? { token: review.continuation, directive: originalDirective } : null;
        setPlan([]);
        setTaskId(null);
        setResearchOutput(null);
        setChatHistory((current) => [...current, {
          id: makeId(),
          role: "assistant" as const,
          content: review.notice ?? review.prompt?.question
            ?? "İsteğini ayrı adımlara böldüm. Hiçbir işlem başlatılmadı.",
          source: "AURA Core · kaynak aralıklı önizleme",
          activeGoalId: review.prompt?.goal_id,
          directiveGoals: review.goals.map(goal => ({
            ...goal,
            source: source.slice(goal.start, goal.end).join(""),
          })),
        }].slice(-40));
        setSessionState("idle");
        setSystemState("idle");
        setTaskState(review.prompt ? "BİLGİ BEKLENİYOR" : "ÖNİZLEME");
        return;
      }
      let projection: { target: string; model: VisualizationModelId } | null = null;

      if (generated.resource_scope === "local-discovery" && generated.steps.length === 0) {
        setTaskId(null);
        setPlan([]);
        setResearchOutput(null);
        setSystemState("executing");
        setTaskState("GITHUB KEŞFİ");
        try {
          const found = await runSelfDiscovery();
          const descriptions = found.items.slice(0, 9).map((item) => [
            "**" + item.repository + "** · ⭐ " +
              (typeof item.stars === "number" ? item.stars : "bilinmiyor") +
              " · Lisans: " + item.license,
            item.description,
            "AURA'ya katkısı: " + item.capability_hint,
            item.url,
            "Paket: " + (item.package_status ?? "Staging bekleniyor") +
              (item.package_error ? " — " + item.package_error : ""),
            "Durum: Owner Control Plane inceleme kuyruğunda (aktivasyon yapılmadı).",
          ].join("\n"));
          const stagingFailures = (found.staging_rejected ?? []).map((failure) =>
            "⚠ Staging reddedildi: " + failure.repository + " — " + failure.reason
          );
          const warnings = (found.failed_queries ?? []).map((failure) =>
            "⚠ GitHub sorgusu başarısız: " + failure.query +
            " — " + failure.reason
          );
          const reply = [
            found.partial
              ? "SelfDiscoveryEngine GitHub taraması kısmen tamamlandı; başarılı sorguların gerçek sonuçları kaydedildi."
              : "SelfDiscoveryEngine gerçek GitHub Public Search taramasını tamamladı.",
            "Yeni öneri: " + (found.new_count ?? 0) +
              " · Kalıcı öneri kuyruğu: " + found.proposal_count,
            "Staging denemesi: " + (found.staging_attempted ?? 0) +
              " · İndirilen: " + (found.staged_count ?? 0) +
              " · Statik doğrulanan: " + (found.verified_count ?? 0) +
              " · Toplam hazır paket: " + (found.static_ready_count ?? 0),
            ...stagingFailures,
            ...warnings,
            ...descriptions,
            descriptions.length === 0
              ? "Bu canlı taramada lisans ve yerel çalışabilirlik filtresini geçen repo bulunamadı."
              : "Repo kayıtları GitHub metadata/README kanıtıdır; güvenli staging kaynak arşivi indirebilir ancak kod çalıştırılmadı.",
            "Bağımsız Owner Control Plane ve sandbox incelemesi olmadan entegrasyon yapılmaz.",
          ].join("\n\n");
          setChatHistory((current) => [...current, {
            id: makeId(), role: "tool" as const,
            content: reply, source: "SelfDiscoveryEngine · GitHub Keşif",
            reviewAvailable: true,
          }].slice(-40));
          setResearchOutput(found);
          const replyId = makeId();
          activeReplyId.current = replyId;
          setChatHistory(current => [...current, { id: replyId, role: "assistant" as const, content: "", source: "Ollama · keşif özeti" }].slice(-40));
          setAssistantDirective("Keşif sonuçlarını doğal Türkçe ile özetle; ham bağlantıları okuma.");
          setAssistantRequestId(current => current + 1);
          setTaskState("HAZIR");
          pushTelemetry(found.partial
            ? "GITHUB TARAMASI KISMİ BAŞARILI · SORGULAR: " + (found.successful_queries ?? 0)
            : "GERÇEK GITHUB REPO TARAMASI TAMAMLANDI");
        } catch (cause) {
          const reason = cause instanceof Error ? cause.message
            : "GitHub keşif hizmeti yanıt vermedi.";
          setChatHistory((current) => [...current, {
            id: makeId(), role: "assistant" as const,
            content: "Canlı GitHub keşfi başarısız: " + reason,
            source: "SelfDiscoveryEngine · GitHub Keşif",
          }].slice(-40));
          setTaskState("BAŞARISIZ");
          setError(reason);
          pushTelemetry("GITHUB KEŞFİ BAŞARISIZ: " + reason);
        } finally {
          setSystemState("idle");
          setSessionState("idle");
        }
        return;
      }

      if (generated.resource_scope === "local-assistant" &&
          generated.steps.length === 0) {
        // A conversation is not an agent task: no task creation, no MCP
        // permissions, no automatic computer/browser action.
        setPlan([]);
        setTaskId(null);
        setResearchOutput(null);
        const replyId = makeId();
        activeReplyId.current = replyId;
        setChatHistory((current) => [...current, { id: replyId, role: "assistant" as const, content: "", source: "Ollama · yerel model" }].slice(-40));
        setAssistantDirective(text.replace(/^aura(?:[\s,:;.!?-]+|$)/i, "").trim() || text);
        setAssistantRequestId((current) => current + 1);
        setSystemState("idle");
        setTaskState("YANIT ÜRETİLİYOR");
        pushTelemetry("YEREL ASİSTAN: YANIT İSTENDİ");
        return;
      }

      const visualizationStep = generated.steps.find(
        (step) => step.capability_id === "3d.visualize"
      );

      if (visualizationStep) {
        const args = visualizationStep.arguments as Record<string, unknown>;
        const allowedModelIds: readonly VisualizationModelId[] = [
          "procedural-object-v1",
          "gear-v1",
          "sphere-v1",
          "motor-v1",
          "house-v1",
          "character-v1",
          "room-v1",
        ];

        const modelId = args?.model_id;
        const rawTarget = args?.target;

        if (
          typeof modelId !== "string" ||
          !allowedModelIds.some((allowed) => allowed === modelId)
        ) {
          throw new Error("Desteklenmeyen görselleştirme modeli kimliği.");
        }

        projection = {
          target: typeof rawTarget === "string" && rawTarget.trim() ? rawTarget.trim().slice(0, 120) : "AURA yordamlı modeli",
          model: modelId as VisualizationModelId,
        };
        if (isCreativeModel(projection.model)) {
          // Original fictional designs are rendered locally. No research or
          // photos are needed, and no new capability or provider is invoked.
          setHologramTarget(projection.target);
          setHologramModelId(projection.model);
          setResearchOutput({ presentation: "local parametric concept; not a generated CAD asset" });
          setPlan(generated.steps);
          setTaskId(null);
          setTaskState("3B TASARIM HAZIR");
          setSystemState("idle");
          setSessionState("idle");
          setChatHistory(current => [...current, {
            id: makeId(), role: "assistant" as const,
            content: "Yerel 3B taslak hazır. Modeli döndürebilir, parçalarını ayırabilir ve ayrıntılarını inceleyebilirsin.",
            source: "AURA · yerel 3B sahne",
          }].slice(-40));
          return;
        }
        // The deterministic visualization service is presentation-only. For
        // an external object obtain a real governed research plan first.
        if (/matris|matrix/i.test(text)) {
          setHologramTarget(projection.target);
          setHologramModelId(projection.model);
          setResearchOutput({ presentation: "illustrative procedural model", health });
          setPlan(generated.steps);
          setTaskId(null);
          const replyId = makeId();
          activeReplyId.current = replyId;
          setChatHistory(current => [...current, { id: replyId, role: "assistant" as const, content: "", source: "Core · yordamlı matris" }].slice(-40));
          setAssistantDirective("AURA çekirdek durumunu mevcut bağlama göre açıkla ve bir takip sorusu sor.");
          setAssistantRequestId(current => current + 1);
          setSystemState("idle");
          return;
        }
        const subject = projection.target.replace(/\b(?:göster|goster|çiz|ciz|yansıt|yansit|visualize|draw|create|make|3b|3d)\b/gi, "").trim();
        generated = await generateTaskPlan("Araştır: " + subject);
        if (!generated.steps.length || generated.steps.some(step => step.capability_id !== "internet.search")) {
          throw new Error("Görselleştirme için doğrulanmış araştırma planı oluşturulamadı.");
        }

      }

      if (
        !generated.steps ||
        generated.steps.length === 0
      ) {
        throw new Error(
          "AURA boş bir yürütme planı oluşturdu.",
        );
      }

      setPlan(generated.steps);

      pushTelemetry(
        `PLAN OLUŞTURULDU: ${generated.steps.length} ADIM`,
      );

      setSystemState("executing");
      setTaskState("YÜRÜTÜLÜYOR");

      const submittedId = makeId();
      setTaskId(submittedId);
      const submitted = await createTask({
        task_id: submittedId,
        principal_id: "local_owner",
        title: text,
        resource_scope:
          generated.resource_scope ||
          "local_default",
        steps: generated.steps,
      });

      // Read authoritative persisted task state; events are observation only.
      const result = await getTask(submitted.task_id);
      lastReportedTaskId.current = result.task_id;
      setTaskId(result.task_id);
      setTaskState(durumMetni(result.state).toLocaleUpperCase("tr-TR"));
      const nextSessionState = operationToSessionState(result.state);
      setSessionState(nextSessionState);

      pushTelemetry(
        `GÖREV ${result.task_id} → ${result.state.toUpperCase()}`,
      );

      if (result.state === "awaiting_approval" || result.state === "pending_approval" || result.steps.some(step => step.approval_id)) {
        setSessionState("awaiting_approval");
        setTaskState("ONAY BEKLENİYOR");
        setSystemState("idle");
        setChatHistory((current) => [...current, {
          id: makeId(), role: "assistant" as const,
          content: "Görev beklemeye alındı. Ayrı yetkili Owner incelemesi gerekli.",
          source: generated.steps.map((step) => step.capability_id).join(", "),
          approvalId: result.steps.find((step) => step.approval_id)?.approval_id ?? null,
        }].slice(-40));
        pushTelemetry("YÜRÜTME ENGELLENDİ — AÇIK ONAY GEREKLİ");
        return;
      }

      if (submitted.task_id === result.task_id && submitted.research_report) {
        const report = submitted.research_report;
        setSystemState("idle");
        setSessionState("idle");
        setResearchOutput(null);
        setTaskState(report.complete ? "RAPOR HAZIR" : "KISMİ ARAŞTIRMA RAPORU");
        setChatHistory(current => [...current, {
          id: makeId(),
          role: "assistant" as const,
          content: report.complete
            ? "Alt araştırmaları tek taslakta topladım. Metni düzenleyebilirsin."
            : "Araştırmanın bir bölümü tamamlanamadı; alınan kaynaklar taslakta duruyor.",
          source: "MCP Gateway · derin araştırma",
          researchSources: submitted.research_sources?.length ? submitted.research_sources : undefined,
          researchComparison: submitted.research_comparison,
          editableResearchReport: report,
        }].slice(-40));
        return;
      }

      if (["failed", "cancelled", "timed_out"].includes(result.state)) {
        setSystemState("idle");
        setTaskState("BAŞARISIZ");
        setSessionState("idle");
        // Only server-returned, bounded step error metadata is shown. Never
        // fabricate a completed result or leave a blank assistant bubble.
        const detail = result.steps.find((step) => step.reason)?.reason;
        const reason = typeof detail === "string" ? detail.slice(0, 280) : "Sağlayıcı veya yetki denetimi tamamlanamadı.";
        const message = `Görev ${result.state}: ${reason}`;
        setChatHistory((current) => [...current, {
          id: makeId(), role: "assistant" as const,
          content: message,
          source: generated.steps.map((step) => step.capability_id).join(", "),
        }].slice(-40));
        setError(message);
        pushTelemetry(`GÖREV SONLANDIRILDI: ${result.state.toUpperCase()}`);
        return;
      }

      if (result.state === "succeeded") {
        setSystemState("idle");
        if (projection) {
          setHologramTarget(projection.target);
          setHologramModelId(projection.model);
        }
        const research = generated.steps.some(step => step.capability_id === "internet.search");
        const sources = research && submitted.task_id === result.task_id && submitted.state === "succeeded"
          ? submitted.research_sources ?? [] : [];
        if (research && sources.length === 0) {
          setResearchOutput(null);
          setChatHistory(current => [...current, {
            id: makeId(), role: "assistant" as const,
            content: "Araştırma sağlayıcısı gösterilebilir kaynak döndürmedi.",
            source: "MCP Gateway · web araştırması",
          }].slice(-40));
          setTaskState("KAYNAK BULUNAMADI");
          setSessionState("idle");
          return;
        }
        const comparison = sources.length ? submitted.research_comparison : undefined;
        setResearchOutput(research ? { sources, comparison, source_verified: false } : result.steps);
        setAssistantTaskEvidenceId(result.task_id);
        const replyId = makeId();
        activeReplyId.current = replyId;
        setChatHistory((current) => [...current, {
          id: replyId, role: "assistant" as const, content: "",
          source: "MCP Gateway · " + generated.steps.map((step) => step.capability_id).join(", "),
          researchSources: sources.length ? sources : undefined,
          researchComparison: comparison,
        }].slice(-40));
        setAssistantDirective(projection ? text + " — Araştırma sonuçlarına dayanarak açıkla. 3B model temsili ve ölçeksizdir; doğrulanmış CAD ya da termal ölçüm değildir. Kullanıcıya hangi bölümü incelemek istediğini sor." : text);
        setAssistantRequestId(
          (current) => current + 1,
        );

        pushTelemetry("YÜRÜTME TAMAMLANDI");
      }
    } catch (cause) {
      setSystemState("idle");
      setTaskState("BAŞARISIZ");
      setSessionState("error");

      const message = cause instanceof AuraApiError
        ? `[${cause.code}] ${cause.message}${cause.requestId ? ` (request: ${cause.requestId})` : ""}`
        : cause instanceof Error
          ? cause.message
          : "AURA yürütmesi başarısız oldu.";

      setError(message);
      setChatHistory((current) => [...current, {
        id: makeId(), role: "assistant" as const, content: message, source: "Core hata tanısı",
      }].slice(-40));
      pushTelemetry(`HATA: ${message}`);
    } finally { executionRef.current = false; }
  }

  function handleSubmit(
    event: FormEvent<HTMLFormElement>
,
  ) {
    event.preventDefault();

    const text = command.trim();

    if (!text || blocked) {
      return;
    }

    replay.stop();
    const localPanel = parseLocalPanelIntent(text);
    if (localPanel) {
      showDrawer(localPanel === "agenda" ? "agenda" : "system");
      setCommand("");
      return;
    }
    const sceneCommand = parseHologramIntent(text);
    if (sceneCommand) {
      const match = hologramIntentStatus(sceneCommand, mainView === "hud" && hologramTarget ? hologramModelId : null);
      const message = match === "no-scene" ? "Önce 3B sahneyi aç."
        : match === "wrong-scene" ? "Bu komut için ilgili modeli aç."
        : match === "requires-engine" ? "Bu kontrol yalnızca motor animasyonunda kullanılabilir."
        : hologramControls.current?.perform(sceneCommand.action) ? projectionMessages[sceneCommand.action]
        : "3B sahne henüz hazır değil.";
      setLocalSceneStatus(message);
    } else {
      void executeDirective(text);
    }
    setCommand("");
  }

  const coreStatus =
    health?.status ?? "offline";

  const gatewayStatus =
    health?.components?.gateway?.status ??
    "unknown";

  const permissionStatus =
    health?.components?.permission_engine?.status ??
    "unknown";

  const kernelStatus =
    health?.components?.kernel?.status ?? "unknown";
  const eventBusStatus =
    health?.components?.event_bus?.status ?? "unknown";
  const learningStatus =
    health?.components?.learning?.status ?? "unknown";

  const isHealthyStatus = (status: string | undefined) =>
    ["ok", "healthy", "ready", "running"].includes(
      (status ?? "").toLowerCase()
    );

  const visibleChatHistory = chatHistory.filter(turn => turn.id !== activeReplyId.current);
  const latestReply = [...visibleChatHistory].reverse().find(turn => turn.role === "assistant");
  const blocked = systemState !== "idle" || sessionBusy;
  const micCapturing = voice.state === "recording" || voice.state === "listening";
  const canReplay = speechEnabled && !blocked && !micCapturing && !fullDuplex.active && !continuousVoice.active;
  const replay = useSpeechReplay(canReplay);
  const voiceVisual = voiceVisualState({
    playback: audioPlaying, playbackLevel: audioEnergy,
    microphone: micCapturing || fullDuplex.active || continuousVoice.active,
    microphoneLevel: Math.max(micCapturing ? voice.amplitude : 0,
      fullDuplex.active || continuousVoice.active ? micEnergy : 0),
    waiting: voice.state === "transcribing" || Boolean(liveReply) || replay.state === "preparing" ||
      sessionState === "processing" || sessionState === "responding",
  });

  const announcements = useEventAnnouncements(taskId, events, visibleSessionState === "awaiting_approval",
    !speechEnabled || systemState !== "idle" || micCapturing || fullDuplex.active || continuousVoice.active
      || replay.active || ["processing", "responding", "speaking", "listening"].includes(visibleSessionState),
    fullDuplex.operationalNotice);

  function insertVoiceReview() {
    if (!voiceReview || blocked) return;
    const updated = appendReviewedTranscript(command, voiceReview.text);
    if (updated === null) return;
    setCommand(updated);
    setVoiceReview(null);
    commandInputRef.current?.focus();
  }
  function applyVoiceHudShortcut(shortcut: VoiceHudShortcut) {
    if (!voiceReview || blocked) return;
    // Keep this a closed, UI-only switch. Never forward a recognized shortcut to Core.
    switch (shortcut) {
      case "status":
        showDrawer();
        break;
      case "capabilities":
        setMainView("capabilities");
        setDrawer(false);
        break;
      case "hud":
        setMainView("hud");
        setDrawer(false);
        break;
    }
    setVoiceReview(null);
  }
  const quick = ["Küçük modern mavi ev tasarla", "Fütüristik yeşil robot karakter oluştur", "Küçük modern çalışma odası tasarla", "Porsche 911'in motorunu göster"];
  function inspectPart(part: string) {
    if (blocked || !hologramTarget) return;
    const text = hologramTarget + " — " + part + " bölümünü açıkla; araştırma kanıtı ile temsili geometrinin farkını belirt.";
    setStreamNotice("");
    setAssistantHistory(visibleChatHistory.filter(turn => !turn.localOnly && (turn.role === "user" || turn.role === "assistant") && turn.content.trim()).slice(-8).map(turn => ({role: turn.role as "user" | "assistant", content: turn.content.slice(0, 4000)})));
    const replyId = makeId();
    activeReplyId.current = replyId;
    setChatHistory(current => [...current, {id: makeId(), role: "user" as const, content: part + " bölümünü incele"}, {id: replyId, role: "assistant" as const, content: "", source: "Ollama · araştırma bağlamı"}].slice(-40));
    setSessionState("processing");
    setAssistantDirective(text);
    setAssistantRequestId(current => current + 1);
  }
  return <>
    <div className="astral-dashboard" data-theme={activeTheme}>
      <AstralAtmosphere />
      <header className="astral-top">
        <div className="astral-brand" data-online={isHealthyStatus(coreStatus)}><i /><b>AURA <span style={{color:"#00e7f1"}}>//</span> CORE</b><small>Core: {durumMetni(coreStatus)} · Gateway: {durumMetni(gatewayStatus)}</small></div>
        <div className="astral-actions">
          {llmOffline && <span className="astral-degraded" role="status">LLM OFFLINE / DEGRADED</span>}
          <button type="button" className="astral-pill" aria-pressed={speechEnabled} onClick={() => {
            if (speechEnabled) { window.dispatchEvent(new Event("aura:voice-mute")); void fullDuplex.interrupt(false); }
            setSpeechEnabled(value => !value);
          }}>{speechEnabled ? "Ses aktif" : "Ses kapalı"}</button>
          <label className="astral-theme-control">
            <span>Tema</span>
            <select className="astral-pill" value={theme} onChange={event => {
              const value = event.currentTarget.value;
              if (value === "system" || value === "light" || value === "dark") setTheme(value);
            }}>
              <option value="system">Sistem</option>
              <option value="light">Açık</option>
              <option value="dark">Koyu</option>
            </select>
          </label>
          <details className="astral-tool-menu">
            <summary className="astral-pill">Araçlar{approvals.length ? " · " + approvals.length : ""}</summary>
            <nav aria-label="AURA araçları">
              <button type="button" className="astral-pill" onClick={event => {
                const details = event.currentTarget.closest("details");
                details?.removeAttribute("open");
                details?.querySelector("summary")?.focus();
                setMainView(mainView === "hud" ? "capabilities" : "hud");
              }}>{mainView === "hud" ? "Yetenek merkezi" : "Sohbete dön"}</button>
              <button type="button" className="astral-pill" onClick={() => showDrawer("image")}>Görüntü stüdyosu</button>
              <button type="button" className="astral-pill" onClick={() => showDrawer("documents")}>Belgeler</button>
              <button type="button" className="astral-pill" onClick={() => showDrawer("voice")}>Ses ayarları</button>
              <button type="button" className="astral-pill" onClick={() => showDrawer()}>Sistem çekirdeği ve evrim</button>
              <a className="astral-pill" href="./recovery.html">Arayüz kurtarma</a>
            </nav>
          </details>
        </div>
      </header>
      {mainView === "capabilities" ? <CapabilityAndToolCenter onInsertDirective={value => { setCommand(value); setMainView("hud"); }} /> :
        <main className={"astral-stage" + (hologramTarget ? " astral-stage-projection" : "")}>
          <div className="astral-stage-caption" aria-hidden="true"><span>PERSONAL INTELLIGENCE</span><strong>ASTRAL INTERFACE</strong><span>CORE / {sessionStateLabel(visibleSessionState)}</span></div>
          <AstralCore state={voiceVisual.state} amplitude={voiceVisual.level} docked={!!hologramTarget} />
          {hologramTarget && <div className="astral-projection">
            <div className="astral-projection-beam" aria-hidden="true" />
            <DynamicHologram3D ref={hologramControls} target={hologramTarget} modelId={hologramModelId} active={true} onInspect={blocked ? undefined : inspectPart} />
            <button type="button" className="astral-pill" onClick={() => { setLocalSceneStatus(""); setHologramTarget(""); }}>Projeksiyonu kapat</button>
          </div>}
        </main>}
      <footer className="astral-bottom">
        <div className="astral-subtitle"><small>AURA · SOHBET</small>{blocked ? sessionStateLabel(visibleSessionState) : "Yazabilir veya mikrofonla konuşabilirsin."}</div>
        {error && <div role="alert" className="astral-degraded">{error}</div>}
        {latestReply?.content && <div className="astral-chips">
          <label className="flex items-center gap-2 text-xs">
            Okuma hızı
            <select className="astral-pill" value={replayRate} disabled={replay.active}
              onChange={event => setReplayRate(Number(event.target.value))}>
              <option value="0.8">0,8×</option><option value="1">1×</option><option value="1.2">1,2×</option>
            </select>
          </label>
          {replay.active
            ? <button type="button" className="astral-pill" onClick={replay.stop}>Okumayı durdur</button>
            : <button type="button" className="astral-pill" disabled={!canReplay || announcements.playing}
                title={!canReplay ? "Tekrar okumak için sesi aç, etkin mikrofonu durdur ve yanıtı bekle." : undefined}
                onClick={() => replay.play(latestReply.content, replayRate)}>Son yanıtı seslendir</button>}
          {replay.message && <span role={replay.state === "error" ? "alert" : "status"} className="text-xs">{replay.message}</span>}
        </div>}
        {voiceReview && <VoiceTranscriptReview pending={voiceReview} draft={command} blocked={blocked}
          onEdit={text => setVoiceReview(current => current ? { ...current, text } : null)} onInsert={insertVoiceReview} onDiscard={() => setVoiceReview(null)} onShortcut={applyVoiceHudShortcut} />}

        {visibleSessionState === "awaiting_approval" && <div className="astral-chips"><button type="button" className="astral-pill" onClick={() => showDrawer()}>Bağımsız Owner onayı gerekiyor · İncele</button><button type="button" className="astral-pill" onClick={() => { setSessionState("idle"); setTaskId(null); setTaskState("BEKLEMEDE"); }}>Yeni komut (onayı değiştirmez)</button></div>}
        <div className="astral-chips">{quick.map(value => <button type="button" className="astral-pill" key={value} disabled={blocked} onClick={() => { void executeDirective(value); setCommand(""); }}>{value}</button>)}<button type="button" className="astral-pill" onClick={() => showDrawer()}>Sistem ve MCP durumu</button><button type="button" className="astral-pill" onClick={() => showDrawer("evolution")}>Yeni evrim önerileri</button></div>
        {diskWarning.active && diskWarning.reading?.warning && <div className="astral-chips">
          <span role="alert">{diskWarning.reading.band === "unavailable"
            ? "Son disk uyarısı açık; yeni ölçüm alınamıyor."
            : "AURA Core’un çalıştığı bilgisayarda disk alanı düşük."}</span>
          <button type="button" className="astral-pill" onClick={diskWarning.stop}>Disk izlemesini durdur</button>
        </div>}
        {localReminder.notice && <div className="astral-chips">
          <span role="status">{localReminder.notice.job === "daily-summary"
            ? "Günün planını gözden geçirme zamanı." : "Disk alanını kontrol etme zamanı."}</span>
          <button type="button" className="astral-pill" onClick={() => {
            if (localReminder.notice?.job === "daily-summary") showDrawer("agenda");
            else showDrawer();
            localReminder.dismiss();
          }}>{localReminder.notice.job === "daily-summary" ? "Ajandayı aç" : "Sistem panelini aç"}</button>
          <button type="button" className="astral-pill" onClick={localReminder.dismiss}>Hatırlatmayı kapat</button>
          <button type="button" className="astral-pill" onClick={localReminder.stop}>Kuralı durdur</button>
        </div>}
        {localSceneStatus && <p className="astral-status" role="status">{localSceneStatus}</p>}
        {(visibleSessionState === "speaking" || replay.active) && <div className="astral-chips">
          <button type="button" className="astral-pill" onClick={() => {
            if (fullDuplex.active) void fullDuplex.interrupt();
            else window.dispatchEvent(new Event("aura:voice-barge-in"));
          }}>Sesi durdur</button>
          {!fullDuplex.active && !continuousVoice.active && !micCapturing && voice.available &&
            <button type="button" className="astral-pill" onClick={() => {
              window.dispatchEvent(new Event("aura:voice-barge-in"));
              voice.start();
            }}>Sesi durdur ve konuş</button>}
        </div>}
        <form className="astral-command" onSubmit={handleSubmit}>
          <button type="button" className="astral-pill" disabled={!voice.available || blocked || fullDuplex.active || continuousVoice.active || replay.active} onClick={voice.state === "recording" || voice.state === "listening" ? voice.stop : voice.start}>{voice.state === "recording" || voice.state === "listening" ? "Durdur" : "Mikrofon"}</button>
          <input ref={commandInputRef} aria-label="AURA komutu" value={command} onChange={event => setCommand(event.target.value)} placeholder="AURA'ya seslenin veya komut yazın…" disabled={blocked} />
          <button type="button" className="astral-pill" aria-pressed={continuousVoice.active} disabled={blocked || fullDuplex.active || micCapturing || replay.active} onClick={() => continuousVoice.active ? continuousVoice.stop() : void continuousVoice.start()}>{continuousVoice.active ? "Dinlemeyi kapat" : "Sürekli dinle"}</button>
          <button type="submit" className="astral-pill astral-send" disabled={blocked || !command.trim()}>İlet</button>
        </form>
        <div className="astral-conversation">
          <button type="button" className="astral-pill" aria-expanded={showChatTools}
            onClick={() => setShowChatTools(open => !open)}>Dosya ve uygulama işlemleri</button>
          {showChatTools && <section className="astral-card" aria-label="Sohbetin yerel araçları">
            <ChatDocumentPicker onResult={showDocumentFindings} />
            <ChatManagedApp onResult={message => setChatHistory(current => [...current, {
              id: makeId(), role: "tool" as const, content: message, source: "Yerel uygulama sağlayıcısı",
              localOnly: true,
            }].slice(-40))} />
          </section>}
          <ChatTranscript turns={visibleChatHistory} focusComposer={() => commandInputRef.current?.focus()} />
          {liveReply && <section className="astral-card" aria-label="Canlı yanıt önizlemesi">
            <p role="status">{liveReply.phase === "connecting" ? "AURA’ya bağlanılıyor…"
              : liveReply.phase === "waiting" ? "İlk yanıt bekleniyor…" : "Yanıt geliyor…"}</p>
            {liveReply.text && <p className="whitespace-pre-wrap break-words" aria-live="off">{liveReply.text}</p>}
            <button type="button" className="astral-pill"
              onClick={() => window.dispatchEvent(new Event("aura:voice-barge-in"))}>Yanıtı durdur</button>
          </section>}
          {streamNotice && <p className="astral-status" role="status">{streamNotice}</p>}
        </div>
        {voice.state !== "idle" && voice.state !== "unavailable" && <div role={voice.state === "error" ? "alert" : "status"} className="astral-status">{voice.message}</div>}
        <div className="astral-status">{sessionStateLabel(visibleSessionState)} · {eventsConnected ? "GÜVENLİ OLAY BAĞLANTISI" : taskState}{continuousVoice.active ? " · " + continuousVoice.message : ""}</div>
      </footer>
      <SystemDrawer open={drawer} startSection={drawerSection} onClose={closeDrawer} sections={{
        system: <section className="astral-card"><h3>CANLI CORE DURUMU</h3>
          <section className="space-y-2" aria-label="Yerel disk alanı uyarısı">
            <h4>Disk alanı uyarısı</h4>
            <p>Bu oturumda AURA Core’un izlediği diskin boş alanını kontrol eder. Dosyaları taramaz veya değiştirmez.</p>
            {diskWarning.available ? <>
              <button type="button" className="astral-pill" aria-pressed={diskWarning.active}
                onClick={diskWarning.active ? diskWarning.stop : diskWarning.start}>
                {diskWarning.active ? "Disk izlemesini durdur" : "Bu oturumda disk alanını izle"}
              </button>
              {diskWarning.active && <p role="status">{!diskWarning.reading ? "Ölçüm bekleniyor."
                : diskWarning.reading.band === "unavailable" ? "Güncel AURA Core ölçümü alınamadı."
                : diskWarning.reading.warning ? "Düşük disk alanı uyarısı etkin." : "Düşük disk alanı uyarısı yok."}</p>}
            </> : <p>Yalnızca aynı cihazdaki yerel AURA oturumunda kullanılabilir.</p>}
          </section>
          <StatusItem label="Çekirdek" value={kernelStatus} /><StatusItem label="Gateway" value={gatewayStatus} /><StatusItem label="PermissionEngine" value={permissionStatus} /><StatusItem label="EventBus" value={eventBusStatus} /><StatusItem label="Öğrenme" value={learningStatus} />
          <p>Görev: {taskState} {taskId && <small>{taskId}</small>}</p><p>Plan: {plan.map(step => step.tool_name).join(" → ") || "Direktif bekleniyor"}</p><p>{sources.length} araştırma olayı · {approvals.length} yetki olayı</p>
          {approvals.map((event, index) => <p key={event.id ?? index}>{event.event ?? event.type}</p>)}
          <a href="http://localhost:8766/" target="_blank" rel="noopener noreferrer">Bağımsız Owner incelemesini aç</a>
          <details><summary>Olay günlüğü</summary>{telemetry.map((line, index) => <p key={index}>{line}</p>)}</details>
        </section>,
        voice: <><SemanticIntentReview draft={command} blocked={blocked} sceneOpen={Boolean(hologramTarget)}
          onNavigate={(target) => {
            if (target === "system_status") showDrawer();
            if (target === "agenda") showDrawer("agenda");
            if (target === "scene_view" && hologramTarget) { setMainView("hud"); closeDrawer(); }
          }} /><section className="astral-card" aria-label="Sesli olay bildirimleri">
          <h3>SESLİ OLAY BİLDİRİMLERİ</h3>
          <p>Bu oturumda görev bitişlerini, onay bekleyen görevleri ve yerel servis uyarılarını ayrıntı okumadan bildirir.</p>
          <button type="button" className="astral-pill" aria-pressed={announcements.enabled}
            disabled={!speechEnabled} onClick={announcements.toggle}>{announcements.enabled ? "Bildirimleri sustur" : "Sesli bildirimleri aç"}</button>
          {announcements.feedback && <p role="status">{announcements.feedback}</p>}
        </section><ChatDocumentPicker onResult={result => { showDocumentFindings(result); closeDrawer(); }} /><FullDuplexPanel voice={fullDuplex} goal={command} replayActive={replay.active} /></>,
        evolution: <><OwnerPreferencePanel /><ContinuousEvolutionQuickControl /><EvolutionReviewPanel /></>,
        image: <><LocalWindowPreview /><SceneCameraPreview /><LocalGlbPreview /><OfflinePhotoStudio /></>,
        documents: <><LocalDocumentPreview /><PersonalKnowledgeHub activeTaskId={taskId ?? undefined} /></>,
        agenda: <LocalCalendarPreview />,
        tools: <><StageCControlPanel /><ScheduleDraftPreview reminder={localReminder} /><LocalMailReview /><details><summary>Kurgusal e-posta örneği</summary><LocalReplyPreview /></details><LocalTaskPreview /><DuckingPreview /><LocalModelReadiness /><details><summary>Model yönlendirme örneği</summary><LocalRoutePreview /></details><LocalParallelResearch /><DeviceInventoryPreview /><LocalPluginManifest /><LocalPatchReview /><DeveloperWorkbench /><RepeatableWorkflows /><CapabilityWorkbench /></>,
      }} />
    </div>
    <AuraJarvisBridge directive={assistantDirective} researchOutput={researchOutput} taskEvidenceId={assistantTaskEvidenceId} replyId={activeReplyId.current} onPreview={handleAssistantPreview} onComplete={handleAssistantComplete} onInterrupted={handleAssistantInterrupted} requestId={assistantRequestId} onStatus={handleVoiceStatus} speakThroughSession={fullDuplex.speak} sessionActive={fullDuplex.active} enableSpeech={speechEnabled} history={assistantHistory} />
  </>;
}
