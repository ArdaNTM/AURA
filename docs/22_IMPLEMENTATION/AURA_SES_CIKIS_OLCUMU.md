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

## Ses metni ve inceleme aşamaları

Çift yönlü sesin mikrofonu kullanıcı tarafından başlatıldığında tarayıcı,
son RMS eşiği aşımı → sessizlik kararı → son ASR metni zamanlarını aynı
tekdüze saatte izler. Sessizlik eşiğinin beklemesi ilk aşamaya dahildir;
ikinci aşama sesin paketlenmesi, sıra beklemesi ve ASR yanıtını kapsar.
İncelenen metni komut alanına alırsan veya yerel HUD kısayolunu seçersen
“Son ses metni zamanlaması” altında bu iki süre ve metin hazır olduktan
seçimine kadar geçen süre ayrı ayrı görünür.

Bu seçim **komutun gönderilmesi değildir** ve ölçüm model yanıtı veya
hoparlör gecikmesini kapsamaz. Yeni ses önceki incelemeyi değiştirmez;
boş, eski oturuma ait, kapatılmış veya bırakılmış incelemeler yeni bir
ölçüm üretmez. Sayaçlar yalnızca sekmenin belleğinde ve geçerli incelemeye
aittir; bu ekran ses veya metni ek bir kayda ya da API'ye göndermez.
Normal mikrofon/sürekli dinleme modları bu teşhise dahil değildir.

## Açık gönderme → ilk sohbet metni

Normal yerel sohbette “Gönder” seçildiğinde tarayıcı tekdüze saati başlatır.
Yerel planlama sonrası, aynı yanıt kimliğine bağlı ilk boş olmayan gerçek
model metni geldiğinde süreyi alır. Yerel düğme/kısayol mesajları, keşif
özetleri, hata metni ve eski oturum yanıtları örnek değildir. Başarısız
veya iptal edilen tur yayınlanmaz; sonraki açık gönderme eski sayıyı temizler. Sonuç başarılı tamamlanmadan gösterilmez. Sayaç metin
geldiğinde durur; sonraki ses işlemlerinin süresi sayıya eklenmez.
Son başarılı ölçüm, sekmede “Son sohbet yanıtı zamanlaması” altında görünür.

Bu ekranın mevcut model yolu yanıtı tek parça döndürür; değer ilk kullanılabilir
**tarayıcı metnidir**, modelin ilk tokenı değildir. Ses metnini komut alanına
almak zamanlayıcıyı başlatmaz; düzenlendikten sonra gönderilen komut da ses
kökenli diye etiketlenmez. İnceleme beklemesi dahil değildir. Tarayıcı ses
ölçümü bağımsızdır; ses olayında doğrulanmış aynı-tur kimliği olmadığından
bu metin örneğiyle birleştirilmez. Fiziksel hoparlör ölçülmez ve bu yerel
zamanlama ölçümü hiçbir API'ye gönderilmez.

Playwright ve Chromium bulunan bir geliştirme ortamında, ayrı terminalde
`AURA_UI_PORT=5198 npm run dev` çalıştır; ardından
`AURA_TEST_URL=http://127.0.0.1:5198 node tests/voice-model-text-browser-smoke.mjs`
gerçek AURA arayüzünü yapay planlama/model yanıtlarıyla sınar. Gerekirse
`AURA_TEST_CHROMIUM` ile kurulu Chromium yolunu ver. Ölçüm gerçek model
performansı değildir.

## Oturum dışı sesli sohbette bölümler arası bekleme

Normal sohbette ilk ses bölümü önceden olduğu gibi tek başına hazırlanır.
Tarayıcı ilk bölümü oynatmaya başlayınca, mevcut yerel ses API'sinde yalnızca
bir sonraki bölüm hazırlanır. Oynatma sırası değişmez, sesler üst üste
binmez ve üçüncü bölüm erkenden istenmez. Amaç uzun yanıtlardaki bölüm
geçişlerini kısaltmaktır; ilk yanıt metni veya ilk ses için yeni bir hız
iddiası değildir. Açık çift yönlü oturum kendi ses sırasını korur.

Susturma ve araya girme bekleyen tarayıcı sentez isteğini iptal eder ve
oynatmayı durdurur. Aynı tur içinde sesi açmak susturulan sırayı yeniden
başlatmaz. Sonraki parçanın sentezi başarısız olursa o anda çalan parça
tamamlanır; sonraki parça atlanmaz, hata normal biçimde gösterilir ve
başarısız tur gecikme örneği sayılmaz.

İsteğe bağlı Chromium karşılaştırmasında aynı Türkçe metin ve aynı sentetik
WAV sabit tutulur; sahte sentez beklemesi 90 ve 170 ms olarak ayrı denenir.
Playwright ve Chromium bulunan ortamda Vite'ı
`AURA_UI_PORT=5198 npm run dev` ile başlatıp
`node tests/voice-prefetch-browser-smoke.mjs` çalıştır. Eski dallarda
aynı test `AURA_EXPECT_LOOKAHEAD=0` ile uygulanır. Bu test fiziksel
hoparlörü veya gerçek Piper/model gecikmesini ölçmez.
