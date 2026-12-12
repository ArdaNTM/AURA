# AURA: tarayıcı ses çıkışı gecikmesinin ölçümü

Tam çift yönlü oturumda `browser_first_audio` şu iki an arasındaki süreyi
ölçer:

1. Tarayıcı, açık ses oturumuyla eşleşen `SpeechAudioReady` olayını alır.
2. Sıradaki ses oynatılırken Web Audio analizörü RMS değeri en az 0,003 olan
   ilk çıkış penceresini görür.

Her klip en fazla bir örnek üretir. Ölçüm tarayıcının tekdüze saatiyle yapılır;
başlangıç sessizliği, çözme ve tarayıcıdaki sıra beklemesi de süreye dahildir.
Sessiz veya ilk çıkış sinyalinden önce iptal edilen klip için örnek gönderilmez.
Oturum kapandığında veya oynatma kesildiğinde bekleyen geri çağrılar yeni
oturuma yazılmaz. Core'a mevcut oturum ve ölçüm süresi dışında mikrofon,
yanıt metni veya ses örneği gönderilmez.

Bu, **tarayıcının tespit ettiği çıkış sinyalidir**; sözün başladığını,
hoparlörden duyulduğunu ya da kullanıcının konuşması bittiğinde başlayan
uçtan uca gecikmeyi ispatlamaz. Gürültü/ses sinyali anlamlı kelime demek
değildir. Sekmenin arka planda kalması veya ses çıkışının kısık olması da
fiziksel ölçümle aradaki farkı artırabilir. STT, model ve TTS hazırlığı bu
aralığın önündedir. Eski ölçüm oynatma başlamadan örnek alıyordu; eski ve
yeni değerleri aynı seride kıyaslama. Mikrofon izni, metin inceleme ve
gönderme davranışı değişmez.

## Doğrulama

```sh
cd aura-ui
node --test tests/voice-output-measurement.test.mjs tests/voice-readiness.test.mjs tests/voice-review.test.mjs
npm run build
```

Playwright ve Chromium bulunan bir ortamda Node 24 ile aşağıdaki isteğe bağlı
test, gerçek Web Audio oynatıcısına 200 ms sessizlik içeren sentetik WAV verir;
tamamen sessiz ve iptal edilen kliplerin örnek üretmediğini de sınar.
`AURA_TEST_CHROMIUM` boşsa Playwright'ın kendi Chromium'u kullanılır.

```sh
AURA_TEST_CHROMIUM=/path/to/chromium node tests/voice-output-browser-smoke.mjs
```

Bir saniyelik hedef için ayrı kabul gerekir: konuşma bitişi, VAD, son ASR,
açık gönderme/onay, modelin ilk metni ve fiziksel ses ayrı zamanlanır.
Kullanıcının incelemede beklediği süreyi ayrıca göster; korumaları atlama.
