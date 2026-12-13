# Nirvana Voice Engine

Nirvana Voice is an opt-in, local voice path:

`browser microphone → local VAD → sherpa-onnx KWS/streaming ASR → streaming LLM → sentence queue → governed Kokoro MCP TTS → ordered Web Audio`

The microphone remains browser-permission controlled. Speech text, wake words,
and audio never grant permission for actions. TTS execution crosses the existing
MCP Gateway and Permission Engine; generated audio is delivered only to the
local UI event stream.

## Safe default

`AURA_NIRVANA_VOICE_ENABLED` defaults to `0`. No package/model is installed,
downloaded, or loaded automatically. The normal local faster-whisper path
continues when the flag is off or sherpa is unhealthy.

## Provision sherpa-onnx

Install the optional package in the same Core environment, then obtain a
compatible transducer model and keyword model under their upstream licenses.
Do not add binaries to this repository. Create a local `core/.env.local` with:

```ini
AURA_NIRVANA_VOICE_ENABLED=1
AURA_SHERPA_MODEL_LICENSE_ACCEPTED=1
AURA_SHERPA_TOKENS_PATH=D:\AURA\voices\sherpa\tokens.txt
AURA_SHERPA_ENCODER_PATH=D:\AURA\voices\sherpa\encoder.onnx
AURA_SHERPA_DECODER_PATH=D:\AURA\voices\sherpa\decoder.onnx
AURA_SHERPA_JOINER_PATH=D:\AURA\voices\sherpa\joiner.onnx
AURA_SHERPA_KEYWORDS_PATH=D:\AURA\voices\sherpa\keywords.txt
```

The keyword file must contain the model-specific BPE tokens for `HEY AURA`
with the single-token result label `@HEY_AURA`. Rerun the existing installer
to migrate an older `@AURA` keyword file; the old label cannot arm the ASR. AURA reports unavailable rather
than silently switching provider if the package, explicit license acknowledgement,
or any model file is absent. Check `GET /api/speech/health` before enabling a
microphone session.

## Kokoro and playback

Kokoro remains the selected `speech.synthesize` MCP provider (`AURA_TTS_PROVIDER=kokoro`).
The UI queues sentence-sized LLM output in source order through Web Audio;
incoming speech cancels that queue and requests a server-side interrupt. There
is no browser cloud-TTS fallback.

## Measurements and acceptance

`GET /api/speech/health` reports bounded p50/p95 samples for completed STT,
TTS-first-audio, and browser-first-audio stages. They are observations for the
current machine/model, not a 500 ms promise. Run:

```powershell
Set-Location D:\AURA\JAS\core
uv sync --frozen
uv run pytest tests/test_full_duplex_session.py tests/test_sherpa_onnx_provider.py -q
Set-Location ..\aura-ui
npm run build
```

For a real local smoke test, start Core with its existing launcher, visit the
local UI, explicitly start the full-duplex session, then verify health before
and after one wake-word utterance. CI uses mocks and does not prove microphone,
model, GPU, or end-to-end latency behavior.

## Revision 2: real PCM chunks and distinct profiles

Separate English KWS (gigaspeech-3.3M) and English streaming ASR
(zipformer-en-2023-06-26) are mandatory when Nirvana is enabled. The
AudioWorklet streams 1600 Float32 samples at 16kHz every 100ms to
`/api/speech/sessions/pcm`. KWS wake samples never replay to ASR. Audio
has local-only HTTP authentication and explicit microphone permission.

Opt-in installation: `core/scripts/install_nirvana_voice_models.py`.
Kokoro ONNX fp16 + voice assets use upstream-published SHA-256. The two
sherpa archives do NOT publish hashes in their GitHub release API; their
first download uses pinned URLs, byte sizes, safe extraction and records a
first-use SHA-256 receipt (TOFU, not independent integrity). Confirm model
licenses and archive hashes through an independent channel before production.

In the isolated worktree, run:

```powershell
Set-Location D:\AURA\JAS-voice-check\core
uv sync --frozen --group dev
uv pip install --python .\.venv\Scripts\python.exe sherpa-onnx kokoro-onnx sentencepiece
.\.venv\Scripts\python.exe .\scripts\install_nirvana_voice_models.py --accept-model-licenses --destination D:\AURA\voice-models --env-file .\.env.local
uv run --no-sync --frozen pytest -q tests/test_sherpa_onnx_provider.py tests/test_nirvana_voice_pcm.py tests/test_full_duplex_session.py
uv run --no-sync --frozen python scripts/verify_final_lock.py
```

Start the standalone test worktree with its own launcher only after tests
pass, local remote-storage prerequisites are available, and Electron
dependencies are installed. Check `/api/speech/health` for separate KWS/ASR
English, Kokoro `en-us`, and model availability. Say "AURA" followed by a
short English command; this is not yet validated on the owner's microphone.

The Work 913ms figure was one *warm* local Ollama time-to-first-token,
not complete wake/ASR/TTS playback latency or a guaranteed target.

## İsteğe bağlı Türkçe konuşma çözümleme

Mevcut İngilizce uyandırma modeli ve `@HEY_AURA` etiketi değişmez.
Sadece komut çözümlemesini Türkçeye almak için, lisansını ve kaynağını
doğruladığınız çok dilli bir **CTranslate2 Faster Whisper** modelini önceden
yerel diske hazırlayın. İngilizceye özel `.en` modeli uygun değildir.
Model dizini en az `config.json`, `model.bin` ve `tokenizer.json` içermelidir.
`AURA_NIRVANA_VOICE_ENABLED=1` ve mevcut KWS değişkenlerine ek olarak:

```ini
AURA_NIRVANA_ASR=whisper-tr
AURA_NIRVANA_WHISPER_MODEL_PATH=D:\aura-voice-models\whisper-multilingual
```

Core'u yeniden başlatıp `/api/speech/health` altında `asr_profile=whisper-tr`,
`asr_language=tr`, `asr_mode=utterance_final` ve `available=true` değerlerini
kontrol edin. Bunlar dosya/paket hazırlığıdır, akustik kabul değildir.
Bu modda İngilizce Sherpa **ASR** dosyaları gerekmez; KWS dosyaları gerekir.
Model indirilmeye çalışılmaz; eksik veya çalışmayan model İngilizceye
geçmez. Türkçe komut çözümlemesi için uyandırma bildirimi geldikten sonra
konuşmaya başlayın. Uyandırma karesi ve önceki ses komut modeline iletilmez.
Komut sanal bellekte en çok 10 saniye tutulur ve sonunda çözümlenir.
Ara metin akışı yoktur; sonuç, mevcut gönderim onayını bekler.
Mikrofon oturumu açıkken KWS, tarayıcıdan gelen PCM'yi yalnızca yerel Core'da
işler. Bu ayar uzak istemci erişimi sağlamaz. Önceki profili geri almak
için iki yeni ayarı kaldırıp Core'u yeniden başlatın.

## Açık ses oturumunda yanıtı dinleme

Gönderdiğiniz metne gelen akıştaki cümleler, yetki denetimli TTS üzerinden
sentezlenir. Güncel Web tam çift yönlü oturumda sesi yalnızca kendi
kimlik doğrulamalı yerel HTTP yanıtından alır. Tarayıcı ilk cümleyi
oynatmaya başladığında sıradaki en fazla bir cümle hazırlanır; önceki ses
bitmeden çalınmaz. Eski SSE ses yayınları bu oturuma ek ses çalmaz.
Araya girmek veya oturumu kapatmak kuyruk ve bekleyen yanıtı iptal eder.
Sekme arka plana geçerse mikrofon oturumu kapanır; tekrar açmak için yeniden
başlatın. Ses metnini onaylamadan model veya araç çalışmaz.

Ses hazırlığında `tts_browser_first_signal`, sentez isteğinin gönderilmesinden
Web Audio analizörünün yanıttaki ilk ses sinyalini görmesine kadar, yanıt
başına bir kez ölçülür. Bu sayıya LLM beklemesi ve fiziksel hoparlör çıkışı
dahil değildir. `browser_first_audio` her parçanın tarayıcıda oynatmaya
verilmesinden ilk analizör sinyaline kadar geçen süredir. Önceden hazırlanmış
sesin sıra beklemesi bu ölçüme dahil değildir. Web ve Core'u aynı sürümden
kullanın; eski Core'da sesli oturumun doğrudan yanıtı bulunmaz.

Türkçe profilde KWS, Whisper ve konuşma/sessizlik modeli, ilk **onaylı**
ses oturumu açılırken hazırlanır. Hazırlıkta ses alınmaz veya üretilmez.
Tarayıcı mikrofonu ancak sunucu hazır dediğinde açar; model açılamazsa
işlem durur. Hazırlanan ağırlıklar Core çalıştığı sürece sonraki oturumlarda
yeniden kullanılır. `stt_prepare` ilk hazırlık süresini ve sonraki hazır
başlatmaları gösterir. `stt_complete` yalnızca son PCM çağrısındaki çözümleme
süresidir; uyandırma veya boş PCM kapanışları, tarayıcı VAD beklemesi, model
yanıtı ve ses oynatımı bu sayıya dahil değildir.

### Türkçe profil için tek yapılandırma komutu

AURA'nın mevcut Core Python ortamında Faster Whisper ile birlikte `piper-tts`,
`sentencepiece` ve Sherpa'yı hazır edin. Sherpa Python paketi ve aynı sürümdeki
native companion paketi birlikte kurulmalıdır. Örneğin Sherpa 2.x kullanıyorsanız
`sherpa-onnx==2.0.4` ile `sherpa-onnx-core==2.0.4` birlikte çözülmeli; yalnızca
Python wheel'ini kopyalamak yeterli değildir. Başka bir ONNX Runtime'ın
`libonnxruntime` dosyasını elle bu pakete bağlamayın.

Lisanslarını kontrol ettiğiniz mevcut çok dilli Whisper klasörünüzü ve Türkçe
Piper modelinizi bir aday kurulumda şu komuta verin:

```powershell
.\.venv\Scripts\python.exe .\scripts\install_nirvana_voice_models.py --profile turkish --accept-model-licenses --destination D:\aura-voice-models --env-file .\.env.local --whisper-model D:\aura-voice-models\whisper --piper-model D:\aura-voice-models\tr_TR-dfki-medium.onnx
```

Piper JSON'u başka bir konumdaysa `--piper-config` ile verin. Bu komut yalnızca
eksikse resmî Sherpa uyandırma modelini indirir; İngilizce transducer ve Kokoro
dosyalarını indirmez veya var olanlarını silmez. Python ve native model,
açıkça belirtilen dosyalar, Türkçe Piper kimliği ve gerçek KWS yüklemesi
doğrulanmadan verilen ortam dosyası değiştirilmez. Bir dosya bulunmadan veya
model belleğe yüklenmeden gerçek mikrofon kabulü sayılmaz; çalışan Core'da
ayrı onayla ses oturumu açın. İngilizce profil için önceki komutun varsayılanı
değişmedi.

Türkçe çözümleme tamamlanırken tarayıcı yeni PCM örneklerini sunucuya
göndermez veya daha sonra yeniden oynatmak için biriktirmez. “Konuşma yerel
olarak çözümleniyor” bitince tekrar konuşulabilir; metni gönderme onayı
değişmez. Gerçek ağ duraklamasında yarım sesle devam etmek yerine mevcut
mikrofon oturumu kapatılır.

İlk uzun, biçimlendirmesiz Türkçe cümlede açık bir virgül veya noktalı virgül
durağı ve ardından başlayan sözcükler geldiğinde, ses için cümlenin tamamı
beklenmez. Yalnızca ilk bölüm bu şekilde erken okunur; kalan metin sıradan
okunur. Kısa, bağlantılı veya biçimlendirilmiş metin önceki cümle sınırı
kuralını kullanmaya devam eder. Bu, uyandırma veya tanıma hızını değiştirmez.

### İsteğe bağlı: yerel sohbet modelini açılışta yükleme

Doğrulanmış eşlenmiş Oracle adayında `start` veya `stage-unit` komutuna
`--local-chat-preload-sha256 <özet>` verin. Bu seçenek varsayılan olarak
kapalıdır. Yalnızca `--model` ile seçilen ve yerel Ollama'ya önceden
kurulmuş modelin **manifest SHA-256** değeriyle etkinleştirin
(`/api/tags` yanıtındaki 64 karakterlik `digest`; GGUF dosyasının özeti değil).
Ollama'yı yalnız loopback'e bağlayın ve Ollama Cloud'u kapatın
(`OLLAMA_NO_CLOUD=1`). AURA model indirmez veya bir konuşma metni yollamaz;
açılışta eşleşen tek modeli bir kez yükler, beş dakika bellekte kalmasını ister.
Uyuşmayan özet, eksik model veya yükleme hatası bu isteğe bağlı profilde
başlamayı durdurur. 60 saniyelik yükleme sınırı aşılırsa ayarı kapatın veya
sunucu kaynaklarını kontrol edin. Bu yöntem ilk isteğin model yükleme maliyetini
açılışa taşır; model bellekten düşerse kazanım kaybolur ve sesli uçtan uca
gecikme için tek başına yeterli değildir.

Soğuk açılış 30 saniyeyi aşabiliyorsa işlem için `--timeout 90` seçin.
Bu seçenek verilmemişse `--check` yeni bir model yükleme çağrısı yapmaz.
Ön yükleme Core süreci başlamadan önce, doğrulanmış paket başlatıcısının
çocuğunda çalışır; tek başına standart Core başlangıcı değişmez.

### İsteğe bağlı: kesin saat ve tarih yanıtları

Yerel Owner sesli sohbetinde `AURA_LOCAL_CLOCK_TIMEZONE=Europe/Berlin`
(veya kendi IANA saat diliminiz) ayarlanırsa “Saat kaç?”, “Bugün günlerden ne?”
ve “Bugünün tarihi nedir?” gibi tek parçalı Türkçe sorular, sistem saatiyle
doğrudan yanıtlanır. Saat dilimi ayarlanmamışsa davranış değişmez. Bileşik
istekler, başka şehirlere ait saatler ve uzak cihaz geçidi bu kısa yola
girmez. Bu yanıtlar modeli çağırmaz veya sohbet hafızasına yazılmaz;
yetkili ses oynatma ve uyandırma kuralları değişmez.

### İsteğe bağlı: yerel Owner sohbetinin ilk model yanıtını öne alma

Bu seçenek yalnız sabitlenmiş yerel **Qwen3 4B Instruct 2507 Q4_K_M** ile çalışır.
Core'u hazır olmadan önce başlatan operatör, aynı ortamda sırayla şunları çalıştırır:

```bash
export AURA_RUNTIME=ollama AURA_MODEL=qwen3:4b-instruct-2507-q4_K_M
export AURA_BACKEND_ENDPOINT=http://127.0.0.1:11434
export AURA_LOCAL_CHAT_PRELOAD_SHA256=0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0
export AURA_LOCAL_OWNER_PREFIX_PREFILL=1 AURA_OLLAMA_FAST_RESPONSE=1
python -m aura_core.application.local_model_preload && python -m aura_core
```

Ollama Cloud'u kapalı tutun (`OLLAMA_NO_CLOUD=1`). Bu seçenek yükleme ve ilk
istem hesaplamasının bir bölümünü açılışa taşır. Yalnız sabit, herkese açık
varsayılan sohbet yönergesi ile sabit bir bağlantı sorusu kullanır; geçmiş,
hafıza, kişisel ayarlar veya canlı araç listesi gönderilmez. Bir jeton sınırı,
25 saniyelik hazırlık sınırı ve beş dakika bellekte tutma isteği vardır.
Bellek boşalırsa veya profil değişirse kazanım azalabilir. Bu ölçüm, dış
HTTPS cihaz arayüzü ya da mikrofon ve ses oynatma gecikmesi için geçerli değildir.

### İsteğe bağlı: Türkçe Whisper CPU kullanımı

Türkçe kurulum komutuna `--stt-cpu-threads 4` ekleyerek, yerel Whisper'ın CPU
iş parçacığı sayısını seçebilirsiniz. Aralık 1–16; seçenek yoksa mevcut
`AURA_STT_CPU_THREADS` ayarı ve varsayılan çalışma değişmez. Kendi CPU'nuzda
aynı konuşmalarla ölçmeden bunu her donanım için bir hız garantisi saymayın.
Bu seçenek uyandırma eşiğini, konuşma içeriğini veya tanıma ayarlarını değiştirmez.
