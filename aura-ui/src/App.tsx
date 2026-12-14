import AstralCore from "./components/AstralCore";
import AstralAtmosphere from "./components/AstralAtmosphere";
import SystemDrawer, { type DrawerSection } from "./components/SystemDrawer";
import "./astral-hud.css";
import "./voice-home.css";
import HomeActions from "./components/HomeActions";
import BrowserConnectionNotice from "./components/BrowserConnectionNotice";
import LocalCoreConnectionCheck from "./components/LocalCoreConnectionCheck";
import { homeSessionLabel } from "./components/homeShortcuts";
import DynamicHologram3D, { type VisualizationModelId } from "./components/DynamicHologram3D";
import type { HologramControls } from "./components/DynamicHologram3D";
import { hologramIntentStatus, parseHologramIntent, type HologramAction } from "./components/hologramIntent";
import { isCreativeModel } from "./components/creativeScenes";
import CapabilityWorkbench from "./components/CapabilityWorkbench";
import CapabilityAndToolCenter from "./components/CapabilityAndToolCenter";
import ChatTranscript, { type ChatTurn } from "./components/ChatTranscript";
import EvolutionReviewPanel from "./components/EvolutionReviewPanel";
import SemanticIntentReview from "./components/SemanticIntentReview";
import { parseLocalPanelIntent } from "./components/localPanelIntent";
import OfflinePhotoStudio from "./components/OfflinePhotoStudio";
import LocalDocumentPreview from "./components/LocalDocumentPreview";
import LocalWindowPreview from "./components/LocalWindowPreview";
import LocalGlbPreview from "./components/LocalGlbPreview";
import ScheduleDraftPreview from "./components/ScheduleDraftPreview";
import { useDiskWarning } from "./automation/useDiskWarning";
import { useSessionReminder } from "./automation/useSessionReminder";
import LocalCalendarPreview from "./components/LocalCalendarPreview";
import LocalMailReview from "./components/LocalMailReview";
import LocalReplyPreview from "./components/LocalReplyPreview";
import LocalTaskPreview from "./components/LocalTaskPreview";
import DuckingPreview from "./components/DuckingPreview";
import LocalRoutePreview from "./components/LocalRoutePreview";
import LocalModelReadiness from "./components/LocalModelReadiness";
import LocalParallelResearch from "./components/LocalParallelResearch";
import DeviceInventoryPreview from "./components/DeviceInventoryPreview";
import LocalPluginManifest from "./components/LocalPluginManifest";
import LocalPatchReview from "./components/LocalPatchReview";
import StageCControlPanel from "./components/StageCControlPanel";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

import {
  AuraApiError,
  createTask,
  generateTaskPlan,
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
  type VoiceSessionState,
} from "./voice/sessionState";

import VoiceTranscriptReview from "./components/VoiceTranscriptReview";
import { stageVoiceReview, type ReviewedTranscript, type VoiceCaptureSource, type VoiceHudShortcut } from "./voice/reviewTranscript";
import { finishReview, type CaptureStageTiming, type ReviewedVoiceTiming } from "./voice/voiceStageTiming";
import {
  beginModelTextTiming, completeModelTextTiming, observeModelText,
  type ModelTextTiming, type ModelTurnOutcome,
} from "./voice/modelTextTiming";
import { useSpeechReplay } from "./voice/useSpeechReplay";
import { OrderedAudioPlayback } from "./voice/orderedAudioPlayback";
import { useAuraVoice } from "./voice/useAuraVoice";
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
  const localReminder = useSessionReminder();
  const diskWarning = useDiskWarning();
  const [mainView, setMainView] = useState<"capabilities" | "hud">("hud");
  const [drawer, setDrawer] = useState(false);
  const [drawerSection, setDrawerSection] = useState<DrawerSection>("system");
  const drawerOpenRef = useRef(false);
  const drawerFocusOrigin = useRef<HTMLElement | null>(null);
  const showDrawer = useCallback((section: DrawerSection = "system") => {
    if (!drawerOpenRef.current) {
      drawerFocusOrigin.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      drawerOpenRef.current = true;
    }
    setDrawerSection(section);
    setDrawer(true);
  }, []);
  const closeDrawer = useCallback(() => {
    if (!drawerOpenRef.current) return;
    drawerOpenRef.current = false;
    const origin = drawerFocusOrigin.current;
    drawerFocusOrigin.current = null;
    setDrawer(false);
    requestAnimationFrame(() => {
      if (!drawerOpenRef.current && origin?.isConnected) origin.focus();
    });
  }, []);
  const [speechEnabled, setSpeechEnabled] = useState(true);
  const [llmOffline, setLlmOffline] = useState(false);
  const [audioEnergy, setAudioEnergy] = useState(0);
  const [micEnergy, setMicEnergy] = useState(0);
  const executionRef = useRef(false);
  const [chatHistory, setChatHistory] = useState<ChatTurn[]>([]);
  const [assistantHistory, setAssistantHistory] = useState<Array<{role: "user" | "assistant"; content: string}>>([]);
  const activeReplyId = useRef<string | null>(null);
  const reviewedOutput = useRef<{ replyId: string; playback: OrderedAudioPlayback } | null>(null);
  useEffect(() => () => {
    void reviewedOutput.current?.playback.close().catch(() => undefined);
    reviewedOutput.current = null;
  }, []);
  const modelTextTiming = useRef<ModelTextTiming>();
  const [lastModelTextMs, setLastModelTextMs] = useState<number>();
  const handleAssistantDelta = useCallback((delta: string, replyId: string | null) => {
    if (!replyId || replyId !== activeReplyId.current) return;
    modelTextTiming.current = observeModelText(modelTextTiming.current, replyId, delta, performance.now());
    setLlmOffline(false);
    setChatHistory((current) => current.map((turn) =>
      turn.id === replyId ? { ...turn, content: turn.content + delta } : turn
    ));
  }, []);
  const handleAssistantTurnEnd = useCallback((replyId: string, outcome: ModelTurnOutcome) => {
    const matchesActive = replyId === activeReplyId.current;
    if (reviewedOutput.current?.replyId === replyId) reviewedOutput.current = null;
    const result = completeModelTextTiming(modelTextTiming.current, replyId, matchesActive ? outcome : "cancelled");
    modelTextTiming.current = result.pending;
    if (result.sampleMs !== undefined) setLastModelTextMs(result.sampleMs);
  }, []);
  const [researchOutput, setResearchOutput] =
    useState<unknown>(null);

  const [assistantDirective, setAssistantDirective] =
    useState("");
  const shortReviewedReplyId = useRef<string | null>(null);

  const [assistantRequestId, setAssistantRequestId] =
    useState(0);

  const [command, setCommand] = useState("");
  const commandInputRef = useRef<HTMLInputElement>(null);
  const [composerOpen, setComposerOpen] = useState(false);
  const [voiceReview, setVoiceReview] = useState<ReviewedTranscript | null>(null);
  const [lastVoiceTiming, setLastVoiceTiming] = useState<ReviewedVoiceTiming>();
  const [replayRate, setReplayRate] = useState(1);
  const stageTranscript = useCallback((value: string, source: VoiceCaptureSource, timing?: CaptureStageTiming) => {
    setVoiceReview(pending => stageVoiceReview(pending, value, source, timing));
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

  const fullDuplex = useFullDuplexAura(
    (directive, timing) => stageTranscript(directive, "full-duplex", timing),
    (status) => {
      if (status === "speaking") setSessionState("speaking");
      else if (status === "listening") setSessionState(current => current === "processing" || current === "responding" || current === "awaiting_approval" ? current : "listening");
      else if (status === "idle") setSessionState("idle");
      else if (status === "error") setSessionState("error");
    },
  );

  const handleVoiceStatus = useCallback((
    status: "processing" | "ready" | "speaking" | "error",
    errorMessage?: string,
    degraded?: boolean,
  ) => {
    if (status === "error") setLlmOffline(Boolean(degraded));
    if (status === "speaking") setLlmOffline(false);
    setSessionState(status === "ready" ? "idle" : status);
    if (status === "ready") {
      setSystemState("idle");
      setTaskState("HAZIR");
      setError(null);
      pushTelemetry("ASİSTAN YANITI TAMAMLANDI · HAZIR");
    }
    if (status === "error") {
      setChatHistory((current) => current.map((turn) =>
        turn.id === activeReplyId.current && !turn.content
          ? { ...turn, content: errorMessage ?? "Yerel model yanıtı alınamadı." }
          : turn
      ));
      // A successful task can still fail while generating or playing its answer.
      // Keep the task summary and lifecycle state consistent with that failure.
      setTaskState("ERROR");
      setSystemState("idle");
      setSessionState("error");
      setError(errorMessage ?? "Sesli yanıt tamamlanamadı. Hata ayrıntılarını inceleyip yeniden deneyin.");
      pushTelemetry("ASİSTAN YANITI BAŞARISIZ");
    }
  }, []);

  useEffect(() => {
    const update = (event: Event) => setAudioEnergy(Number((event as CustomEvent<number>).detail) || 0);
    window.addEventListener("aura:audio-energy", update);
    return () => window.removeEventListener("aura:audio-energy", update);
  }, []);
  useEffect(() => {
    const timer = window.setInterval(() => setMicEnergy(fullDuplex.amplitudeRef.current), 70);
    return () => clearInterval(timer);
  }, [fullDuplex.amplitudeRef]);
  const captureSessionState = captureToSessionState(voice.state);
  const visibleSessionState =
    captureSessionState === "listening" ||
    (captureSessionState === "processing" && sessionState === "idle") ||
    (captureSessionState === "error" && sessionState === "idle")
      ? captureSessionState
      : fullDuplex.speaking ? "speaking" : fullDuplex.active && sessionState === "idle" ? "listening" : sessionState;

  const sessionBusy =
    visibleSessionState === "processing" ||
    visibleSessionState === "responding" ||
    visibleSessionState === "speaking" ||
    visibleSessionState === "awaiting_approval";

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
    explicitlySentAt?: number,
  ) {
    const text = directive.trim();

    if (!text || executionRef.current || sessionBusy || systemState !== "idle") return;
    executionRef.current = true;
    setLocalSceneStatus("");
    setHologramTarget("");
    setAssistantHistory(chatHistory.filter((turn) =>
      (turn.role === "user" || turn.role === "assistant") && turn.content.trim()
    ).slice(-8).map((turn) => ({ role: turn.role as "user" | "assistant", content: turn.content.slice(0, 4000) })));
    setChatHistory((current) => [...current, { id: makeId(), role: "user" as const, content: text }].slice(-40));
    setError(null);
    setSessionState("processing");
    setSystemState("thinking");
    setTaskState("PLANLANIYOR");

    pushTelemetry(
      `DİREKTİF ALINDI: ${text}`,
    );

    try {
      let generated = await generateTaskPlan(text);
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
        if (explicitlySentAt !== undefined) modelTextTiming.current = beginModelTextTiming(replyId, explicitlySentAt);
        setChatHistory((current) => [...current, { id: replyId, role: "assistant" as const, content: "", source: "Ollama · yerel model" }].slice(-40));
        setAssistantDirective(text.replace(/^aura(?:[\s,:;.!?-]+|$)/i, "").trim() || text);
        setAssistantRequestId((current) => current + 1);
        setSystemState("idle");
        setTaskState("YANIT ÜRETİLİYOR");
        pushTelemetry("YEREL ASİSTAN: MODEL YANITI BAŞLATILDI");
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
        setResearchOutput(result.steps);
        const replyId = makeId();
        activeReplyId.current = replyId;
        setChatHistory((current) => [...current, {
          id: replyId, role: "assistant" as const, content: "",
          source: "MCP Gateway · " + generated.steps.map((step) => step.capability_id).join(", "),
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
    submitExplicitCommand(command, performance.now());
  }

  function submitExplicitCommand(input: string, explicitlySentAt: number): boolean {
    const text = input.trim();
    if (!text || blocked || executionRef.current) return false;
    modelTextTiming.current = undefined;
    setLastModelTextMs(undefined);
    replay.stop();
    const localPanel = parseLocalPanelIntent(text);
    if (localPanel) {
      showDrawer(localPanel === "agenda" ? "agenda" : "system");
      setCommand("");
      return true;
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
      void executeDirective(text, explicitlySentAt);
    }
    setCommand("");
    return true;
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

  const latestReply = [...chatHistory].reverse().find(turn => turn.role === "assistant");
  const blocked = systemState !== "idle" || sessionBusy;
  const micCapturing = voice.state === "recording";
  const classicMicPending = voice.state === "requesting" || voice.state === "transcribing";
  const canReplay = speechEnabled && !blocked && !micCapturing && !fullDuplex.active;
  const replay = useSpeechReplay(canReplay);
  const announcements = useEventAnnouncements(taskId, events, visibleSessionState === "awaiting_approval",
    !speechEnabled || systemState !== "idle" || micCapturing || fullDuplex.active
      || replay.active || ["processing", "responding", "speaking", "listening"].includes(visibleSessionState),
    fullDuplex.operationalNotice);

  function sendVoiceReview(reviewed: ReviewedTranscript) {
    // Requires an explicit click on this exact displayed transcript. Draft edits
    // must use the composer instead of being silently dropped or submitted.
    if (voiceReview !== reviewed || command.trim() || blocked) return;
    const explicitlySentAt = performance.now();
    if (!submitExplicitCommand(reviewed.text, explicitlySentAt)) return;
    setLastVoiceTiming(finishReview(reviewed.timing, explicitlySentAt));
    setVoiceReview(null);
  }

  function sendShortVoiceReview(reviewed: ReviewedTranscript) {
    const text = reviewed.text.trim();
    if (voiceReview !== reviewed || command.trim() || blocked || executionRef.current ||
        !speechEnabled || !text || text.length > 500) return;
    const explicitlySentAt = performance.now();
    const replyId = makeId();
    activeReplyId.current = replyId;
    // The normal-route timing series must not include the short route.
    modelTextTiming.current = undefined;
    setLastModelTextMs(undefined);
    replay.stop();
    setError(null);
    setPlan([]);
    setTaskId(null);
    setResearchOutput(null);
    setAssistantHistory([]);
    shortReviewedReplyId.current = replyId;
    // Open Web Audio inside the trusted review click, not after model/TTS
    // returns. Browsers can restrict starting audio without user activation.
    if (fullDuplex.active) {
      fullDuplex.prepareReviewedOutput();
    } else {
      void reviewedOutput.current?.playback.close().catch(() => undefined);
      const playback = new OrderedAudioPlayback();
      reviewedOutput.current = { replyId, playback };
      void playback.prepare().catch(() => undefined);
    }
    setChatHistory(current => [...current,
      { id: makeId(), role: "user" as const, content: text },
      { id: replyId, role: "assistant" as const, content: "", source: "Ollama · kısa sesli yanıt" },
    ].slice(-40));
    setSessionState("processing");
    setAssistantDirective(text);
    setAssistantRequestId(current => current + 1);
    setLastVoiceTiming(finishReview(reviewed.timing, explicitlySentAt));
    setVoiceReview(null);
  }

  function correctVoiceReview(reviewed: ReviewedTranscript, corrected: ReviewedTranscript) {
    if (blocked) return;
    setVoiceReview(current => current === reviewed ? corrected : current);
  }

  function insertVoiceReview() {
    if (!voiceReview || blocked) return;
    const text = voiceReview.text;
    setLastVoiceTiming(finishReview(voiceReview.timing, performance.now()));
    setCommand(current => current.trim() ? current.trimEnd() + " " + text : text);
    setVoiceReview(null);
    setComposerOpen(true);
    requestAnimationFrame(() => commandInputRef.current?.focus());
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
        closeDrawer();
        break;
      case "hud":
        setMainView("hud");
        closeDrawer();
        break;
    }
    setLastVoiceTiming(finishReview(voiceReview.timing, performance.now()));
    setVoiceReview(null);
  }
  function discardVoiceReview() {
    setVoiceReview(null);
    setLastVoiceTiming(undefined);
  }
  function inspectPart(part: string) {
    if (blocked || !hologramTarget) return;
    const text = hologramTarget + " — " + part + " bölümünü açıkla; araştırma kanıtı ile temsili geometrinin farkını belirt.";
    setAssistantHistory(chatHistory.filter(turn => (turn.role === "user" || turn.role === "assistant") && turn.content.trim()).slice(-8).map(turn => ({role: turn.role as "user" | "assistant", content: turn.content.slice(0, 4000)})));
    const replyId = makeId();
    activeReplyId.current = replyId;
    setChatHistory(current => [...current, {id: makeId(), role: "user" as const, content: part + " bölümünü incele"}, {id: replyId, role: "assistant" as const, content: "", source: "Ollama · araştırma bağlamı"}].slice(-40));
    setSessionState("processing");
    setAssistantDirective(text);
    setAssistantRequestId(current => current + 1);
  }
  return <>
    <div className="astral-dashboard">
      <AstralAtmosphere />
      <header className="aura-home-header">
        <p className="aura-home-brand">AURA</p>
        <HomeActions modalOpen={drawer} approvalCount={approvals.length} speechEnabled={speechEnabled}
          onSpeechToggle={() => {
            if (speechEnabled) { window.dispatchEvent(new Event("aura:voice-mute")); void fullDuplex.interrupt(false); }
            setSpeechEnabled(value => !value);
          }} onOpen={showDrawer} onSwitchView={() => setMainView(view => view === "hud" ? "capabilities" : "hud")}
          capabilityView={mainView === "capabilities"} />
      </header>
      {mainView === "capabilities" ? <CapabilityAndToolCenter onInsertDirective={value => { setCommand(value); setComposerOpen(true); setMainView("hud"); }} /> :
        <main className={"astral-stage" + (hologramTarget ? " astral-stage-projection" : "")}>
          <AstralCore state={visibleSessionState} amplitude={visibleSessionState === "speaking" ? audioEnergy : Math.max(micEnergy, voice.amplitude)} docked={!!hologramTarget} />
          {hologramTarget && <div className="astral-projection">
            <div className="astral-projection-beam" aria-hidden="true" />
            <DynamicHologram3D ref={hologramControls} target={hologramTarget} modelId={hologramModelId} active={true} onInspect={blocked ? undefined : inspectPart} />
            <button type="button" className="astral-pill" onClick={() => { setLocalSceneStatus(""); setHologramTarget(""); }}>Projeksiyonu kapat</button>
          </div>}
        </main>}
      <footer className="astral-bottom">
        {mainView === "hud" && <div className="aura-home-conversation">
          {!latestReply?.content && <h1>Nasıl yardımcı olabilirim?</h1>}
          {latestReply?.content && <p className="aura-home-reply" tabIndex={0}>{latestReply.content}</p>}
          <span className="aura-home-session" role="status">{fullDuplex.acousticWakeActive && !fullDuplex.wakeDetected && !blocked
            ? "Hey AURA bekleniyor." : blocked || micCapturing || fullDuplex.active
            ? homeSessionLabel(visibleSessionState) : ""}</span>
        </div>}
        {llmOffline && <p role="status" className="astral-degraded">Dil modeli çevrimdışı. Bazı özellikler kullanılamıyor.</p>}
        {error && <div role="alert" className="astral-degraded">{error}</div>}
        {latestReply?.content && <details className="aura-home-replay"><summary>Yanıtı yeniden dinle</summary><div className="astral-chips">
          <label className="flex items-center gap-2 text-xs">
            Okuma hızı
            <select className="astral-pill" value={replayRate} disabled={replay.active}
              onChange={event => setReplayRate(Number(event.target.value))}>
              <option value="0.8">0,8×</option><option value="1">1×</option><option value="1.2">1,2×</option>
            </select>
          </label>
          {replay.active && replay.kind === "response"
            ? <button type="button" className="astral-pill" onClick={replay.stop}>Okumayı durdur</button>
            : <button type="button" className="astral-pill" disabled={!canReplay || announcements.playing || replay.active}
                title={!canReplay ? "Tekrar okumak için sesi aç, etkin mikrofonu durdur ve yanıtı bekle." : undefined}
                onClick={() => replay.play(latestReply.content, replayRate)}>Son yanıtı seslendir</button>}
          {replay.kind === "response" && replay.message && <span role={replay.state === "error" ? "alert" : "status"} className="text-xs">{replay.message}</span>}
        </div></details>}
        {voiceReview && <VoiceTranscriptReview pending={voiceReview} hasDraft={Boolean(command.trim())} blocked={blocked}
          onSend={sendVoiceReview} onSendShort={speechEnabled ? sendShortVoiceReview : undefined} onEdit={correctVoiceReview} onInsert={insertVoiceReview} onDiscard={discardVoiceReview} onShortcut={applyVoiceHudShortcut}
          playback={{ allowed: canReplay && !announcements.playing, active: replay.active,
            transcriptActive: replay.active && replay.kind === "transcript",
            message: replay.kind === "transcript" ? replay.message : "", error: replay.state === "error",
            play: text => replay.play(text, 1, "transcript"), stop: replay.stopTranscript }} />}
        {!voiceReview && lastVoiceTiming && <details className="text-xs">
          <summary>Son ses metni zamanlaması</summary>
          <dl>
            <dt>Son algılanan ses → sessizlik kararı</dt><dd>{Math.round(lastVoiceTiming.lastVoiceToVadMs)} ms</dd>
            <dt>Sessizlik kararı → son ses metni</dt><dd>{Math.round(lastVoiceTiming.vadToFinalAsrMs)} ms</dd>
            <dt>Ses metni → inceleme seçimin</dt><dd>{Math.round(lastVoiceTiming.reviewWaitMs)} ms</dd>
          </dl>
          <p>Bu ölçüm yanıt veya hoparlör gecikmesini içermez.</p>
        </details>}

        {lastModelTextMs !== undefined && <details className="text-xs">
          <summary>Son sohbet yanıtı zamanlaması</summary>
          <p>Gönder → ilk görünür model metni: {Math.round(lastModelTextMs)} ms.</p>
          <p>Yerel planlama ve yanıtın tarayıcıya gelişini içerir. İnceleme beklemesi ve ses çıkışı dahil değildir.</p>
        </details>}

        {visibleSessionState === "awaiting_approval" && <div className="astral-chips"><button type="button" className="astral-pill" onClick={() => showDrawer()}>Bağımsız Owner onayı gerekiyor · İncele</button><button type="button" className="astral-pill" onClick={() => { setSessionState("idle"); setTaskId(null); setTaskState("BEKLEMEDE"); }}>Yeni komut (onayı değiştirmez)</button></div>}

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
        <BrowserConnectionNotice />
        {mainView === "hud" && <LocalCoreConnectionCheck />}
        <div className="aura-home-controls">
          <button type="button" className="astral-pill aura-home-mic"
            aria-pressed={micCapturing || fullDuplex.active}
            disabled={!fullDuplex.active && !micCapturing && !classicMicPending && (!voice.available || blocked || fullDuplex.busy || replay.active)}
            onClick={fullDuplex.active ? () => void fullDuplex.stop() : micCapturing || classicMicPending ? voice.stop : voice.start}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
              {micCapturing || fullDuplex.active ? <rect x="7" y="7" width="10" height="10" rx="1"/> : <><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11v1a7 7 0 0 0 14 0v-1M12 19v3m-3 0h6"/></>}
            </svg>
            {fullDuplex.singleCaptureFinished ? "Ses oturumunu bitir" : micCapturing || fullDuplex.active ? "Dinlemeyi durdur" : classicMicPending ? "Ses işlemini iptal et" : "Konuş"}
          </button>
          <details className="aura-home-text" open={composerOpen} onToggle={event => setComposerOpen(event.currentTarget.open)}>
            <summary>Yazarak devam et</summary>
            <form className="astral-command" onSubmit={handleSubmit}>
              <input ref={commandInputRef} aria-label="AURA komutu" value={command} onChange={event => setCommand(event.target.value)} placeholder="AURA’ya yaz…" disabled={blocked} />
              <button type="submit" className="astral-pill astral-send" disabled={blocked || !command.trim()}>Gönder</button>
            </form>
          </details>
        </div>
        {voice.state === "unavailable" && <p className="astral-status">Bu tarayıcıda yerel mikrofon kaydı kullanılamıyor. Yazarak devam edebilirsin.</p>}
        {voice.state !== "idle" && voice.state !== "unavailable" && <div role={voice.state === "error" ? "alert" : "status"} className="astral-status">{voice.message}</div>}
        {fullDuplex.acousticWakeActive && <p role="status" className="astral-status">{fullDuplex.message}</p>}
        {fullDuplex.acousticWakeActive && fullDuplex.partialTranscript &&
          <p className="astral-status">Geçici döküm: {fullDuplex.partialTranscript}</p>}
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
          <p>{durumMetni(coreStatus)} · {eventsConnected ? "Olay bağlantısı açık" : "Olay bağlantısı kapalı"}</p><p>Görev: {taskState} {taskId && <small>{taskId}</small>}</p><p>Plan: {plan.map(step => step.tool_name).join(" → ") || "Direktif bekleniyor"}</p><p>{sources.length} araştırma olayı · {approvals.length} yetki olayı</p>
          {approvals.map((event, index) => <p key={event.id ?? index}>{event.event ?? event.type}</p>)}
          <a href="http://localhost:8766/" target="_blank" rel="noopener noreferrer">Bağımsız Owner incelemesini aç</a>
          <details><summary>Olay günlüğü</summary>{telemetry.map((line, index) => <p key={index}>{line}</p>)}</details>
        </section>,
        voice: <><section className="astral-card" aria-label="Mikrofon seçenekleri">
          <h3>Mikrofon seçenekleri</h3>
          <p>Hey AURA yerel ses modeliyle algılanır. Yalnız bu oturum için mikrofon açılır; komut önce incelemeye gelir.</p>
          <button type="button" className="astral-pill" aria-pressed={fullDuplex.acousticWakeActive}
            disabled={!fullDuplex.acousticWakeActive && (blocked || fullDuplex.active || fullDuplex.busy || micCapturing || replay.active)}
            onClick={() => fullDuplex.acousticWakeActive ? void fullDuplex.stop() : void fullDuplex.start("acoustic")}>
            {fullDuplex.acousticWakeActive ? "Dinlemeyi kapat" : "Hey AURA’yı dinle"}
          </button>
          <button type="button" className="astral-pill"
            disabled={blocked || fullDuplex.active || fullDuplex.busy || micCapturing || replay.active}
            onClick={event => { if (event.nativeEvent.isTrusted) void fullDuplex.start("acoustic", true); }}>
            Hey AURA: tek komut dinle
          </button>
          <p>Tek komutta mikrofon döküm hazır olunca kapanır. Yanıtı almak için metni inceleyip gönder.</p>
          {fullDuplex.singleCaptureFinished && <button type="button" className="astral-pill"
            onClick={() => void fullDuplex.stop()}>Ses oturumunu bitir</button>}
          {replay.active && <button type="button" className="astral-pill" onClick={replay.stop}>Okumayı durdur</button>}
        </section><SemanticIntentReview draft={command} blocked={blocked} sceneOpen={Boolean(hologramTarget)}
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
        </section><ChatTranscript turns={chatHistory} /><FullDuplexPanel voice={fullDuplex} goal={command} replayActive={replay.active} /></>,
        evolution: <><ContinuousEvolutionQuickControl /><EvolutionReviewPanel /></>,
        image: <><LocalWindowPreview /><LocalGlbPreview /><OfflinePhotoStudio /></>,
        documents: <LocalDocumentPreview />,
        agenda: <LocalCalendarPreview />,
        tools: <><section className="astral-card" aria-label="Örnek komutlar">
          <h3>Örnek komutlar</h3>
          <div className="astral-chips">
          {["Küçük modern mavi ev tasarla", "Fütüristik yeşil robot karakter oluştur", "Küçük modern çalışma odası tasarla", "Porsche 911'in motorunu göster"].map(value =>
            <button type="button" className="astral-pill" key={value} disabled={blocked}
              onClick={() => { closeDrawer(); void executeDirective(value); setCommand(""); }}>{value}</button>)}
          </div>
        </section><StageCControlPanel /><ScheduleDraftPreview reminder={localReminder} /><LocalMailReview /><details><summary>Kurgusal e-posta örneği</summary><LocalReplyPreview /></details><LocalTaskPreview /><DuckingPreview /><LocalModelReadiness /><details><summary>Model yönlendirme örneği</summary><LocalRoutePreview /></details><LocalParallelResearch /><DeviceInventoryPreview /><LocalPluginManifest /><LocalPatchReview /><CapabilityWorkbench /></>,
      }} />
    </div>
    <AuraJarvisBridge directive={assistantDirective} researchOutput={researchOutput} requestId={assistantRequestId} onStatus={handleVoiceStatus} speakThroughSession={fullDuplex.speakInOrder} sessionActive={fullDuplex.active} enableSpeech={speechEnabled} preparedReviewedOutput={reviewedOutput.current} shortReviewed={activeReplyId.current !== null && activeReplyId.current === shortReviewedReplyId.current} history={assistantHistory} replyId={activeReplyId.current} onDelta={handleAssistantDelta} onTurnEnd={handleAssistantTurnEnd} />
  </>;
}
