import LocalProductCamera from "./LocalProductCamera";
import LocalVisualDiff from "./LocalVisualDiff";
import LocalVideoFrame from "./LocalVideoFrame";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { getCapabilityCenter, getContinuousEvolutionStatus, getSelfPatches, getPendingApprovals,
  type CapabilityCenterResponse, type ContinuousEvolutionStatus, type SelfPatchReview, type PendingApproval } from "../api/client";

export type DrawerSection = "system" | "voice" | "evolution" | "image" | "documents" | "agenda" | "tools";
const tabs: Array<[DrawerSection, string]> = [
  ["system", "Sistem"], ["voice", "Sohbet ve ses"], ["evolution", "Evrim ve hafıza"], ["image", "Görüntü"], ["documents", "Belgeler"], ["agenda", "Yerel takvim"], ["tools", "Yetenekler"],
];

export default function SystemDrawer({ open, onClose, startSection, sections }: {
  open: boolean; onClose: () => void; startSection: DrawerSection;
  sections: Record<DrawerSection, ReactNode>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const [section, setSection] = useState<DrawerSection>(startSection);
  useEffect(() => {
    if (open) setSection(startSection);
  }, [open, startSection]);
  useEffect(() => {
    const node = dialog.current;
    if (!open || !node) return;
    if (!node.open) node.showModal();
    return () => { if (node.open) node.close(); };
  }, [open]);
  useEffect(() => {
    body.current?.scrollTo(0, 0);
  }, [section]);
  const [center, setCenter] = useState<CapabilityCenterResponse | null>(null);
  const [evolution, setEvolution] = useState<ContinuousEvolutionStatus | null>(null);
  const [patches, setPatches] = useState<SelfPatchReview[] | null>(null);
  const [approvals, setApprovals] = useState<PendingApproval[] | null>(null);
  useEffect(() => {
    if (!open || section !== "system") return;
    let alive = true;
    const refresh = () => {
      void getCapabilityCenter().then(value => { if (alive) setCenter(value); }).catch(() => { if (alive) setCenter(null); });
      void getContinuousEvolutionStatus().then(value => { if (alive) setEvolution(value); }).catch(() => { if (alive) setEvolution(null); });
      void getSelfPatches().then(value => { if (alive) setPatches(value.items); }).catch(() => { if (alive) setPatches(null); });
      void getPendingApprovals().then(value => { if (alive) setApprovals(Array.isArray(value) ? value : null); }).catch(() => { if (alive) setApprovals(null); });
    };
    refresh();
    const timer = window.setInterval(refresh, 10000);
    return () => { alive = false; clearInterval(timer); };
  }, [open, section]);
  if (!open) return null;
  const providers = new Map<string, number>();
  center?.tools.filter(t => t.gateway_registered).forEach(t => providers.set(t.provider_id, (providers.get(t.provider_id) ?? 0) + 1));
  return (
    <dialog ref={dialog} className="astral-drawer" aria-labelledby="aura-drawer-heading"
      onCancel={event => { event.preventDefault(); onClose(); }}
      onClick={event => { if (event.target === event.currentTarget) {
        const rect = event.currentTarget.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right
          || event.clientY < rect.top || event.clientY > rect.bottom) onClose();
      } }}>
      <div className="astral-drawer-heading"><div><small>AURA // CONTROL PLANE</small><h2 id="aura-drawer-heading">Sistem Çekirdeği &amp; Evrim</h2></div><button autoFocus onClick={onClose} type="button" aria-label="Kapat">×</button></div>
      <nav className="astral-drawer-nav" aria-label="Panel bölümleri">
        {tabs.map(([id, label]) => <button key={id} type="button" aria-pressed={section === id}
          aria-controls={"aura-drawer-section-" + id} onClick={() => setSection(id)}>{label}</button>)}
      </nav>
      <div ref={body} className="astral-drawer-body">
        <section id="aura-drawer-section-system" aria-label="Sistem özeti" className="astral-drawer-section" hidden={section !== "system"}>
        <section className="astral-metrics" aria-label="Canlı envanter özeti">
          <div><strong>{evolution?.active_providers?.length ?? "—"}</strong><span>Aktif evrim sağlayıcısı</span></div>
          <div><strong>{approvals?.length ?? "—"}</strong><span>Bekleyen onay</span></div>
          <div><strong>{patches?.length ?? "—"}</strong><span>Self-Patch taslağı</span></div>
        </section>
        <section className="astral-card"><h3>BAĞIMSIZ ATTESTOR</h3><p className="astral-indicator" data-healthy={["IDLE","SCANNING"].includes(evolution?.attestor_health?.state ?? "") && !evolution?.attestor_health?.last_error}>{evolution?.attestor_health?.state ?? "BİLİNMİYOR"}</p>
          {evolution?.attestor_health?.last_success ? <small>Son başarılı tarama: {new Date(evolution.attestor_health.last_success * 1000).toLocaleString("tr-TR")}</small> : null}
          {evolution?.attestor_health?.last_error && <p role="status">{evolution.attestor_health.last_error}</p>}
          <p>{evolution ? evolution.active_count + " aktif evrim yeteneği · " + evolution.queued_packages + " kuyrukta" : "Evrim durumu alınamadı"}</p>
        </section>
        <section className="astral-card"><h3>AKTİF EVRİM SAĞLAYICILARI</h3>{evolution?.active_providers ? (evolution.active_providers.length ? evolution.active_providers.map(p => <p key={p.repository}>{p.repository} · {p.tool_count} araç</p>) : <p>Aktif evrim sağlayıcısı yok.</p>) : <p>Durum alınamadı.</p>}</section>
        <section className="astral-card"><h3>PERMISSION ENGINE · ONAYLAR</h3>{approvals === null ? <p>Onay kuyruğu alınamadı.</p> : approvals.length === 0 ? <p>Bekleyen onay yok.</p> : approvals.map(a => <article key={a.approval_id}><strong>{a.capability_id}</strong><p>{a.operation_id} · {a.resource_scope}</p><small>{a.status} · {a.approval_id}</small></article>)}<a href="http://localhost:8766/" target="_blank" rel="noopener noreferrer">Bağımsız Owner incelemesini aç</a></section>
        <section className="astral-card"><h3>GATEWAY KAYITLARI</h3>{center ? (providers.size ? Array.from(providers, ([id, count]) => <p key={id}>{id} · {count} araç</p>) : <p>Kayıtlı araç yok.</p>) : <p>Kayıtlar alınamadı.</p>}<small>Kayıtlı olmak yürütme izni anlamına gelmez.</small></section>
        <section className="astral-card"><h3>SELF-PATCH İNCELEME</h3>{patches === null ? <p>İnceleme kuyruğu alınamadı.</p> : patches.length === 0 ? <p>Bekleyen taslak yok.</p> : patches.map(p => <article key={p.draft_id}><strong>{p.path}</strong><p>{p.summary}</p><small>{p.state} · {p.draft_id.slice(0, 12)}</small><p>{p.test_plan}</p></article>)}
        <small>Salt okunur · Bağımsız Owner incelemesi ve release kapısı gerekli.</small></section>
          {sections.system}
        </section>
        {tabs.filter(([id]) => id !== "system").map(([id, label]) => (
          <section key={id} id={"aura-drawer-section-" + id} aria-label={label}
            className="astral-drawer-section" hidden={section !== id}>
              {id === "image" && section === id && <LocalProductCamera />}
              {sections[id]}
              {id === "image" && section === id && <LocalVisualDiff />}
              {id === "image" && section === id && <LocalVideoFrame />}
            </section>
        ))}
      </div>
    </dialog>
  );
}
