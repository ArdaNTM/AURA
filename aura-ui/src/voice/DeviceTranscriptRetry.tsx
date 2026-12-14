import { useEffect, useRef, useState } from "react";
import { validSelection, WAV_HEADER } from "./deviceWavSelection";

type Props = {
  recording: File;
  working: boolean;
  retryCount: number;
  alternative: string | null;
  onRetry: (start: number, end: number) => void;
  onAccept: () => void;
  onDismiss: () => void;
  onDiscard: () => void;
};

export function DeviceTranscriptRetry(props: Props) {
  const { recording, working, retryCount, alternative, onRetry, onAccept, onDismiss, onDiscard } = props;
  const duration = Math.floor((recording.size - WAV_HEADER) / 32);
  const [start, setStart] = useState("0");
  const [end, setEnd] = useState(String(duration));
  const [url, setUrl] = useState("");
  const player = useRef<HTMLAudioElement>(null);

  useEffect(() => {
    const objectUrl = URL.createObjectURL(recording);
    setUrl(objectUrl);
    const audio = player.current;
    return () => {
      audio?.pause();
      URL.revokeObjectURL(objectUrl);
    };
  }, [recording]);

  const selected = !!start && !!end && validSelection(recording, Number(start), Number(end));
  return <section className="space-y-2" aria-label="Ses kaydından metni düzelt">
    <p className="text-sm text-cyan-200/80">
      Bu kayıt yalnızca bu sekmede tutulur. Dinleyip ilgili bölümü seç. Yeniden çevirmek için yalnız o bölüm geçide gönderilir.
      Sonuç, mevcut metni kendiliğinden değiştirmez. En fazla üç deneme yapılabilir.
    </p>
    <audio ref={player} src={url || undefined} aria-label="Yerel kaydı dinle" controls preload="metadata" />
    <div className="flex flex-wrap gap-2">
      <label className="grid gap-1">Başlangıç (ms)
        <input type="number" min={0} max={duration} step={1} value={start}
          onChange={event => setStart(event.target.value)} />
      </label>
      <label className="grid gap-1">Bitiş (ms)
        <input type="number" min={0} max={duration} step={1} value={end}
          onChange={event => setEnd(event.target.value)} />
      </label>
    </div>
    <div className="flex flex-wrap gap-2">
      <button type="button" className="astral-pill"
        disabled={!selected || working || retryCount >= 3 || alternative !== null}
        onClick={() => { player.current?.pause(); onRetry(Number(start), Number(end)); }}>
        Seçili bölümü yeniden yazıya çevir
      </button>
      <button type="button" className="astral-pill" onClick={onDiscard}>Yerel sesi kaldır</button>
    </div>
    {alternative !== null && <div className="space-y-2" aria-label="Yeniden çevrilen bölüm">
      <p className="whitespace-pre-wrap break-words">{alternative}</p>
      <p className="text-sm text-cyan-200/80">Bu bölümü seçersen inceleme alanındaki metnin tamamının yerini alır. Mesaj taslağın değişmez.</p>
      <button type="button" className="astral-pill" onClick={onAccept}>Mevcut metnin yerine bu bölümü kullan</button>{" "}
      <button type="button" className="astral-pill" onClick={onDismiss}>Mevcut metni koru</button>
    </div>}
  </section>;
}
