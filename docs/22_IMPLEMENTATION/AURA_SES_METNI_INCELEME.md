# AURA: ses metnini doğrudan incele ve gönder

Mikrofonun yazıya çevirdiği metin önce **Ses metnini incele** kartına gelir.
Görünen metni olduğu gibi kullanmak için **Bu metni gönder** düğmesini
seçebilirsin; komut alanına alıp tekrar göndermen gerekmez. Bu düğme yalnızca
komut alanında mevcut bir yazılı taslak yoksa görünür. Düzenlemek için
**Komut alanına al**, taslağını koruyarak birleştirmek için **Komut alanına
ekle** seçeneği durur.

Metni tanımak, kartı açmak veya metni taslağa almak komut göndermez. Doğrudan
gönderme, normal yazılı formun kullandığı yolu izler. İzin gerektiren işlemlerde
mevcut Core/Owner sınırları devam eder. Başka bir işlem sürüyorsa gönderme
engellenir. Çift yönlü oturum zaten açık ise yanıtın seslendirilmesi aynı
oturumda kalır; bu özellik mikrofonu kendiliğinden açmaz.

İsteğe bağlı Chromium denemesi gerçek AURA sayfasıyla sahte mikrofon ve
sentetik STT/model yanıtları kullanır. Playwright ve Chromium önceden
kuruluysa bir terminalde `AURA_UI_PORT=5198 npm run dev`, diğerinde
`node tests/voice-review-send-browser-smoke.mjs` çalıştır. Gerekirse
`AURA_TEST_CHROMIUM` ile kurulu tarayıcı yolunu ver. Fiziksel mikrofon,
gerçek tanıma kalitesi ve gerçek ses çıkışı bu testin kapsamında değildir.
