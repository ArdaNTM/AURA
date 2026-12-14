# Oracle A1 adayının iki paketini birlikte hazırla

Bir aday, aynı Git commit’inden üretilen **AURA Core kaynak arşivi** ve
**Core’a bağlı olmayan statik web ZIP’i** içerir. Bu araç Oracle’a yükleme,
ağ servisi açma veya hesap işlemi yapmaz. Web ZIP’i oturum, konuşma veya
cihaz eşleştirme sağlamaz.

Güvendiğin aday commit’ini yerel depoda seç. Python 3.13, Git, Node.js 24
ve npm olan bir Linux hazırlama makinesinde, repo kökünden:

```sh
COMMIT="$(git rev-parse HEAD)"
python3.13 core/deployment/oci/oci_a1_candidate.py build \
  --repo . --commit "$COMMIT" --output-dir ./aura-a1-aday
```

Hedef dizin daha önce bulunmamalı. Komut kilitli npm bağımlılıklarına
erişir; tamamen çevrimdışı bir derleme değildir. Tekrarlanabilirliği
karşılaştırırken Node.js ve npm’in **tam sürümlerini** sabit tut; bunlar
web paketinde kayıtlıdır. Çıkışın son satırı makinece okunabilir JSON’dur.
`index_sha256` ve tam commit’i aday dizininden bağımsız, güvenilir bir
yerde sakla. Hazır dizinde tam üç dosya olmalı:

- `AURA-A1-CANDIDATE.json` (tamamlanma işareti ve iki arşivin özetleri)
- `AURA-A1-CORE.tar.gz` (Core kaynak arşivi)
- `AURA-A1-WEB.zip` (statik web arayüzü)

Kopyalama ya da teslimden sonra **güvenilen araç klasöründen** (bu betik
ve beraberindeki Core ve web paketleme betikleri) ve bağımsız
kaydettiğin commit ve özetle doğrula:

```sh
python3.13 /YOL/GUVENILIR/oci_a1_candidate.py verify \
  --directory ./aura-a1-aday --commit "$COMMIT" \
  --index-sha256 "$EXPECTED_INDEX_SHA256"
```

Doğrulama internete çıkmaz, arşiv açmaz, dosya çalıştırmaz. Beklenen
bildirim ve iki arşivin özeti, tam dosya seti veya commit eşleşmezse durur.
Bu kriptografik imza veya Oracle çalışırlık kanıtı değildir; bağımsız özet
olmadan kaynağı doğrulanmış sayma. Core’u hazırlamadan önce
[Oracle A1 kurulum reçetesindeki](README.tr.md) mevcut arşiv ve açılan
kaynak ağacı doğrulamasını da uygula. Kurulum yetkisi ayrıca gerekir.

### İki paketi tek komutla yerel Linux'ta prova et

Hazırlıkta kullandığın güvenilir kaynak ağacının **test bağımlılıkları kurulu**
Python ortamından çalıştır. Bu komut paket kurmaz; sağlanan Python ortamında
Core ve pytest yoksa durur. Özet, paketin içinden değil ayrı güvenilir
kayıttan gelmelidir.

```sh
python -B core/deployment/oci/oci_a1_candidate_rehearse.py \
  --directory "$ADAY_DIZINI" --commit "$COMMIT" --index-sha256 "$ADAY_SHA256"
```

Komut paketleri doğrular, geçici özel dizine kopyalar, statik ana sayfayı
yerel HTTP'de açıp Türkçe ve API'den ayrı olduğunu denetler. Ardından açılan
Core'u gerçek giriş noktasıyla başlatır ve yalnızca yerel sentetik
sağlayıcıyla Türkçe yanıtı sınar. Bittiğinde süreçler ve geçici dizin
kapanır. Tarayıcı ile Core birbirine bağlanmaz; OCI, cihaz eşleme,
mikrofon, kamera veya gerçek model performansı sınanmaz.

### İki sürüm arasında yerel geri dönüş provası

Önceki ve yeni sürüm için iki ayrı doğrulanmış paket çifti kullan. Commit ve
dizin özeti değerlerini güvenilir yayın kaydından ayrı ayrı al; paketin
içindeki dizin dosyasını tek başına güven kaynağı sayma. Core test
bağımlılıkları bulunan Linux ortamında:

```bash
python -B core/deployment/oci/oci_a1_candidate_rollout_rehearse.py \
  --baseline-directory "$ESKI_PAKET" \
  --baseline-commit "$ESKI_COMMIT" \
  --baseline-index-sha256 "$ESKI_DIZIN_SHA256" \
  --candidate-directory "$YENI_PAKET" \
  --candidate-commit "$YENI_COMMIT" \
  --candidate-index-sha256 "$YENI_DIZIN_SHA256"
```

Her iki çift özel bir geçici dizine doğrulanarak kopyalanır. Prova; önceki
sürümü, yeni sürümü, sonra yeniden önceki sürümü seçip aynı statik Web ve
test yanıtlı Core kontrollerini üç kez çalıştırır. Yeni sürümün kontrolü
başarısız ama geri dönüş doğrulanmışsa çıkış kodu 3; paketin kimliği,
başlangıç kontrolü veya geri dönüş doğrulanamazsa kod 2. Sağlıklı yürüyüşte
kod 0. `--simulate-candidate-health-failure` aynı kontrolleri uygulayıp karar
aşamasında yapay bir hata canlandırır; başarılı geri dönüşü
`candidate_check: simulated_failure` ile gösterir.

Bu geçici sürüm seçimi provasıdır; çalışan servisi, veritabanını veya
Oracle hesabını değiştirmez. Gerçek trafik yönlendirme, kesintisiz geçiş,
veri şeması uyumluluğu veya canlı Oracle geri dönüşü doğrulanmış sayılmaz.

### Doğrulanmış Core kaynaklarından yerel sohbet önizlemesi

Sabit yanıtlı geliştirme demosu pakette yoktur. Doğrulanmış A1 Core kaynak
arşivindeki ayrı metin önizlemesi yalnızca tek kullanıcılı, güvenilen ve
Core ile tarayıcının **aynı makinede** olduğu bir ortam içindir. Bu arayüzü
telefon, başka bir cihaz, LAN, ters vekil veya tünel üzerinden sunma. Uzak/headless A1 sunucusunda yerel tarayıcı yoksa bunun
yerine uygun olduğunda terminal sohbet istemcisini kullan.

Core’u bu komut kurmaz, başlatmaz veya yapılandırmaz. Core’un ayrı, yerel
sohbet kanalı önceden yetkili olarak çalışıyor olmalı. Açılmış ve bağımsız
özetle doğrulanmış kaynak ağacının kökünde:

```sh
python3.13 -B scripts/local_chat_demo/preview.py --preview --core-port 8000
```

Ayrı `aura-chat-` sohbet anahtarını yalnızca gizli terminal istemine gir.
Owner anahtarını kullanma; anahtarı komuta veya tarayıcıya yazma. Terminalde
görünen rastgele `http://127.0.0.1:PORT/` adresini aynı makinede aç.
Bu önizleme paket kurulurken otomatik başlamaz. İşin bitince Ctrl+C.

### Doğrulanmış Core paketinden aynı makinede HTTPS sohbeti

Yeni kaynak arşivinde yalnız dört HTTPS sohbet dosyası bulunur; özel anahtar,
sertifika, kullanıcı verisi ve cihaz listesi arşive girmez. Eski arşivler bu
komutla başlatılmaz; kendi eski kaynak doğrulama akışları değişmez.

Önce güvenilen arşiv özetini kontrol et ve arşivi yalnız servis kullanıcısının
yazabildiği, 0700 izinli yeni bir dizine çıkar. Core’un ayrı loopback sohbet
kanalı ve tarayıcının güvendiği **127.0.0.1 IP SAN** içeren TLS sertifikası
önceden hazırlanmış olmalı. Çıkarılmış paketten değil, **güvenilen araç
klasöründeki** komuttan başlat:

```sh
python3.13 -B /YOL/GUVENILIR/oci_a1_launch_local_https.py \
  --stage-dir "$HAZIRLIK" --commit "$COMMIT" \
  --bundle-manifest-sha256 "$GUVENILEN_KAYNAK_MANIFEST_SHA256" \
  --cert /guvenli/tls.crt --tls-key /guvenli/tls.key \
  --core-key-file /guvenli/core-key --devices /guvenli/devices.json
```

Kaynak manifest özeti bağımsız, güvenilen kayıttan alınır; aday dizini
özetinden farklıdır. Anahtar ve cihaz listesi paketin dışında, servis
kullanıcısına ait 0600 kipli normal dosyalar olmalı. Tarayıcıda
`https://127.0.0.1:8443/` adresini yalnız aynı makinede aç. Tarayıcıya Core
veya Owner anahtarını verme; yalnız ayrı cihaz anahtarı kullanılır. Komut,
kurulum ya da Core/Ollama başlatma yapmaz, ağdan erişim açmaz. Başka
cihaza, tünele veya ters vekile sunma. İşin bitince Ctrl+C.

### Derlenmiş AURA arayüzüyle cihaz sohbeti

Yukarıdaki aynı-makine HTTPS başlatıcıya, aynı commit'teki eşleştirilmiş
`AURA-A1-WEB.zip` dosyasını `--stock-web-bundle`, bağımsız doğruladığın
Web ZIP SHA-256 değerini `--stock-web-sha256` ile ekle.
Başlatıcı çalıştıktan sonra `https://127.0.0.1:8443/cihaz` yolunu aç
(portu değiştirdiysen yeni portu kullan). Bu aynı AURA Web derlemesinin
yalnız cihaz sohbeti görünümüdür. Ayrı cihaz anahtarı gerekir. Owner
uygulaması, görevler, araçlar, kamera ve mikrofon çalıştırılmaz; yalnızca
sabit `/chat/reply` akışına bağlanır. Anahtar ve sohbet bu sekme dışına
kaydedilmez. Önceki basit HTTPS metin istemcisi `/` adresinde değişmez.
Statik ZIP tek başına yine Core'a bağlanmaz. Bu yerel çalışma, başka
cihazla eşleme, internete açma veya Oracle kurulumu değildir.

### Tek komutla aynı makinede birleşik Core + Web'i aç

Bu seçenek önceki sentetik provadan farklıdır: doğrulanmış çiftin
Core girişini ve Web arşivini tek komutla aynı makinede açar; mevcut
**yerel** Ollama hizmetindeki kurulu modeli kullanır. Python ortamına
Core'un kilitli bağımlılıklarını önceden kur. Paket/model indirmez,
servis kurmaz veya var olan bir Core’u devralmaz. Bu yalnız metin profilinde
Core harici MCP sağlayıcıları başlatmaz. Core ve Ollama loopback
sınırında kalır. Cihaz kayıt dosyası, tarayıcının güvendiği 127.0.0.1 IP SAN
içeren TLS sertifikası ve özel anahtarı önceden hazırlanmış olmalı.
Anahtar ve cihaz kayıt dosyası servis hesabına ait, 0600 kipli normal
dosyalar olmalı.

```sh
python -IB /YOL/GUVENILIR/oci_a1_launch_pair.py \
  --directory "$ADAY_DIZINI" --commit "$COMMIT" --index-sha256 "$ADAY_SHA256" \
  --cert /guvenli/tls.crt --tls-key /guvenli/tls.key \
  --devices /guvenli/devices.json --model qwen3:4b-instruct-2507-q4_K_M
```

TLS sertifikasını ayrı bir CA imzaladıysa bu CA sertifikasını
`--trust-ca` ile ekle; TLS denetimini kapatma. Portlar varsayılan olarak
Core 8000, HTTPS 8443, Ollama 11434'tür; değiştirmek için `--core-port`,
`--port`, `--ollama-port` kullan. Komut tamamlanmış hazır bildirimi verince
aynı makinede `https://127.0.0.1:8443/cihaz` yolunu aç ve yalnız cihaz
anahtarını gir. Core ve geçit için geçici gizli anahtarlar oluşturulur;
Owner ve servis anahtarı tarayıcıya verilmez. Ctrl+C'de veya bileşenlerden
biri kapanırsa çift birlikte kapanır. Core'un geçici durumu temizlenir.
Yalnız açıkça verdiğin `--tasks-dir` ve `--saved-chat-dir` özel dizinlerde
istemcinin bilerek kaydettiği veriler kapanıştan sonra da durur.

Otomatik çalıştırma için `--check` seçeneğini kullan; hazır kontrolünden
sonra iki süreci kapatır. Gerçek model üzerinden tek sabit Türkçe
deneme sorusu göndermek için ayrıca `--accept-device-key-file` ile bu
hesaba ait 0600 kipli **cihaz** anahtarı dosyasını belirt. Sonuçta yalnız
ilk metin ve toplam süre yazılır; anahtar veya yanıt metni yazılmaz.
Kontrol yalnızca tamamlanan metin akışını doğrular; model kalitesi,
ses, uzaktan erişim, gerçek OCI kurulumu veya cihaz kabulü değildir.

### Cihaz sohbet kayıtlarını ve kişisel görevleri geri al

Bu işlem `/cihaz` görüşme parçalarının ve görev listesinin isteğe bağlı
JSON depolarına özeldir. Core SQLite, PostgreSQL, model, TLS anahtarı,
Owner anahtarı, cihaz oturum kaydı veya cihaz anahtarını taşımaz.
Bu veriler silinmedikçe yeni oturumlar, aynı sunucu hesap kimliğine
yetkilendirildiklerinde ancak listeyi açıkça açarlarsa geri yüklenen
kayıtları görebilirler. Başka hesaplara otomatik açma veya eşitleme yoktur.

Aynı Linux servis kullanıcısıyla, kaynaklardan ayrı 0700 izinli bir üst
dizin hazırla. Yedekleme her depoda geçitle aynı kilidi kullanır; meşgul
bir depoyu kısmen kopyalamaz. İki bayrağı birden veya sadece kullandığın
tek depoyu sağlayabilirsin. Geçitte bu dizinler yalnız kendi kayıtlarına
ayrılmış olmalı:

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py backup \
  --tasks-dir "$TASKS_DIR" --saved-chat-dir "$SAVED_CHAT_DIR" \
  --target "$OZEL_UST_DIZIN/cihaz-yedegi"
```

Çıktıdaki `fingerprint` değerini bağımsız, güvenilir bir kayda al.
Yedek içerikleri şifreli değildir; onları ve özet kaydını özel tut.
Geri yükleme ne var olan geçidi değiştirir ne de dosyaların üzerine yazar:

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py restore \
  --source "$OZEL_UST_DIZIN/cihaz-yedegi" \
  --expected-fingerprint "$GUVENILEN_CIHAZ_YEDEK_OZETI" \
  --target "$OZEL_UST_DIZIN/cihaz-geri-alinan"
```

Sonucu kullanmak için, onaylı yerel başlatmada varsa
`cihaz-geri-alinan/tasks` ve `cihaz-geri-alinan/saved-chat` dizinlerini
seç; eski dizinleri sakla ve geri dönmek istersen sonraki başlatmada
onları seç. Komut canlı bir geçidi yönlendirmez. Bu, uygulama sürümünün
ve Core veritabanının birlikte geri alınması değildir.

### Doğrulanmış ürünü özel Linux dizinine kur ve geri dön

Kurulum, **henüz bulunmayan** bir dizine doğrulanmış Web ZIP'i ve Core
ağacını yerleştirir. Üst dizin kurulum hesabına ait, bağlantısız ve 0700
izinli olmalıdır. Bu komut sistem paketi, servis, Docker, model veya
sertifika kurmaz; hiçbir port açmaz. Başlatmadan önce Core bağımlılıkları
güvenilen Python ortamında, model de yerel Ollama'da hazır olmalıdır.

```sh
python -IB /YOL/GUVENILIR/oci_a1_install_pair.py install \
  --prefix "$OZEL_UST_DIZIN/aura" --directory "$ADAY_DIZINI" \
  --commit "$COMMIT" --index-sha256 "$ADAY_SHA256"

python -IB /YOL/GUVENILIR/oci_a1_install_pair.py start \
  --prefix "$OZEL_UST_DIZIN/aura" --index-sha256 "$ADAY_SHA256" \
  --cert /guvenli/tls.crt --tls-key /guvenli/tls.key \
  --devices /guvenli/devices.json --model qwen3:4b-instruct-2507-q4_K_M
```

Her başlatma paketi ve Core ağacını yeniden denetler. TLS, cihaz ve
veri dosyaları kurulum dizininin dışında kalır. Gerekirse mevcut
başlatıcıdaki `--trust-ca`, `--tasks-dir`, `--saved-chat-dir`, portlar ve
`--check` / `--accept-device-key-file` seçeneklerini aynı şekilde kullan.
`status --prefix ...` seçili paketin kimliğini doğrular; çalışan süreç
durumu göstermez. Varsayılan olarak sunucular yalnız 127.0.0.1 üzerinde çalışır.

Yeni sürümü önceden `add` komutuyla (aynı `install` seçenekleri, bu
kez yönetilen mevcut dizin) hazırla. Bu, çalışan ya da seçili ürünü
değiştirmez. Durdurduktan sonra şu komutla **sonraki başlatmayı** seç:

```sh
python -IB /YOL/GUVENILIR/oci_a1_install_pair.py activate \
  --prefix "$OZEL_UST_DIZIN/aura" --commit "$YENI_COMMIT" \
  --index-sha256 "$YENI_SHA256" --expect-active "$ESKI_SHA256"
```

Sürümü sohbet kontrolünden geçmeden seçmemek için `activate` yerine
`activate-checked` kullan. Adayı `add` ile kurduktan sonra ayrı, boş ve
yalnız loopback üzerinde kullanılacak iki port ile deneme yap:

```sh
python -IB /YOL/GUVENILIR/oci_a1_install_pair.py activate-checked \
  --prefix "$OZEL_UST_DIZIN/aura" --commit "$YENI_COMMIT" \
  --index-sha256 "$YENI_SHA256" --expect-active "$ESKI_SHA256" \
  --cert /guvenli/tls.crt --tls-key /guvenli/tls.key \
  --devices /guvenli/v1-deneme-cihazlari.json \
  --accept-device-key-file /guvenli/deneme-cihazi.key \
  --model qwen3:4b-instruct-2507-q4_K_M --core-port 18000 --port 18443
```

Ayrı bir v1 deneme kaydı ve ona ait kısa ömürlü cihaz anahtarı kullan.
Araç doğrulanmış Web–Core adayını geçici olarak başlatır, cihaz anahtarıyla
HTTPS üzerinden tamamlanan ve metin içeren bir sohbet akışı ister, iki
süreci durdurur ve yalnız başarı durumunda sonraki başlatmayı seçer.
Son satırdaki `selected_after_local_model_check` seçimin yapıldığını
gösterir. Eski özet, bozuk paket, hatalı TLS/anahtar, dolu port veya
tamamlanmayan sohbet geçişi engeller. Denemede dosya/PG hafızası ve özel
ağ erişimi açılmaz; Ollama modelini indirmez veya güncellemez ama yükünü
artırabilir. Bu bir sohbet duman testi, yanıt kalitesi ya da canlı Oracle
kontrolü değildir. Mevcut çalışan sürece ve servis tanımına dokunulmaz.

Aynı kontrolü **seçimi hiç değiştirmeden** yapmak için yukarıdaki komutta
`activate-checked` yerine `check-release` kullan. Adayı veya olası geri
dönüş paketini `--commit` ve bağımsız `--index-sha256` ile, değişmemesi
gereken etkin sürümü bağımsız `--expect-active` ile belirt. Ayrı boş
loopback portları, v1 deneme kaydı ve kısa ömürlü cihaz anahtarı yine
gerekli. Son satırdaki `local_model_check_passed_selection_unchanged`
yalnız yerel sohbet provasını bildirir. Seçim, önceki sürüm kaydı ve
servis dosyası değişmez; prova sonucu sonraki geçişin kontrolü yerine
geçmez. Prova çalışan servise bağlanmaz ancak aynı yerel Ollama'yı
kullanıyorsa model yükünü artırabilir.

Sadece akışın tamamlanmasını değil, anlamlı bir kısa yanıtı da şart
koşmak için `--require-turkish-answer` ekle. Bu seçenek
`activate-checked`, `check-release`, `start` ve doğrudan çift başlatıcı ile çalışır;
`--accept-device-key-file` zorunludur. Araç cihazın gerçek HTTPS sohbet
yolundan Türkçe, tek kelimelik bir bilgi sorusu sorar. Yanlış yanıt,
sorunun tekrarı veya istenenden farklı biçim kontrolü geçmez.
Sohbet metni ve anahtar yazdırılmaz; başarı çıktısında yalnızca
`turkish_short_answer: passed` ve ölçülen süreler görülür. Bu, Türkçe
sohbet kalitesinin genel değerlendirmesi değildir. Ölçüm için
`start --check` kullan; bu sürüm seçimini değiştirmez.

### Hazırlanmış Model Factory sürümünü tek komutla dene

Güvenilir **tam kaynak sürümünden**, kurulu bir paketi ve daha önce
`stage-ollama` ile hazırlanmış, `select-staged` ile seçilmiş modeli birlikte
sına. Bu komut üretim hizmetine geçmez. Üç ayrı boş loopback portu, ayrı bir
test cihaz anahtarı ve 0700 kipli özel model dizinleri kullan. Geçici model
kopyası için yeterli disk bırak; kopya mevcut Ollama hizmetine yazılmaz.
Uygulama paketinin etkin özeti ve model seçimi bağımsız güvenilir kayıttan,
yürütücü özeti de ayrı doğrulanmış dağıtımdan alınmalıdır.

```bash
python3 -IB scripts/model_factory/check_installed_aura.py \
  --registry "$MODEL_KAYDI" --store-root "$ADAY_DEPOLARI" \
  --expect-model "${AKTARIM_SHA}:Q4_K_M" \
  --ollama-binary "$GUVENILIR_OLLAMA" --ollama-sha256 "$OLLAMA_BIN_SHA" \
  --prefix "$KURULUM" --commit "$ADAY_COMMIT" \
  --index-sha256 "$ADAY_PAKET_SHA" --expect-app "$ETKIN_PAKET_SHA" \
  --cert "$TEST_TLS" --tls-key "$TEST_TLS_ANAHTARI" --devices "$TEST_CIHAZLAR" \
  --accept-device-key-file "$TEST_CIHAZ_ANAHTARI" \
  --port 18443 --core-port 18000 --ollama-port 11435
```

Kabulde gerçek Core, HTTPS cihaz anahtarıyla sabit Türkçe soruya modelden
`Ankara` yanıtını alır ve ilk yazı ile toplam yanıt süresini verir.
Bu tek soru genel model kalitesini kanıtlamaz. Yanlış özet, dolu port,
başarısız sohbet veya süreç kesintisinde etkin seçim korunur. İki süreç
durdurulduğunda geri dönüş ayrı `release rollback-staged` ve gerekiyorsa
paketin mevcut `rollback` komutuyla operatöre kalır.

### Hazırlanmış modelle yerel AURA oturumunu aç

Yukarıdaki komutta `--accept-device-key-file` çiftini kaldır ve
`--serve` ekle. Bu kipte `--index-sha256` ile `--expect-app` aynı
etkin uygulamayı göstermelidir. Hazır olduğunda araç yerel HTTPS
`/cihaz` adresini verir; cihaz anahtarını yalnız tarayıcıya gir.
Sabit test sorusu otomatik gönderilmez. İstenirse mevcut görev/hafıza
depo ve izinli cihaz sesi/görsel seçeneklerini ekle; örneğin
`--tasks-dir`, `--saved-chat-dir` ve `--device-piper-config`.
Bunlar kurulum dizini dışındaki mevcut özel girdilerdir.

Komut ön planda kalır; Ctrl+C ile AURA ve geçici model sunucusu
birlikte kapanır. Bir süreç başarısız olursa diğeri de kapanır.
Model ve uygulama seçimi değişmez. Bu kip servis kurmaz, uzak erişim
açmaz ve Oracle'a dağıtım yapmaz.


Başarılı kontrollü geçiş, seçilen aday ve önceki paket kimliğini tek
atomik kayıtta saklar. `status --prefix ...` bu kayıttaki
`checked_at_unix` ve `previous` alanlarını gösterir. Zaman damgası
yalnız o yerel sohbet kontrolüne aittir; çalışan sürecin sağlığını
ya da önceki paketin kontrolü geçtiğini göstermez. Düz `activate`
kontrol kaydı yazmaz ve varsa önceki kontrol kaydını kaldırır.

Kontrollü geçişi geri almak için bağımsız olarak sakladığın **iki** özeti
ver. Yalnız `status` çıktısından kopyalanan özetleri güven kaynağı
olarak kullanma:

```sh
python -IB /YOL/GUVENILIR/oci_a1_install_pair.py rollback \
  --prefix "$OZEL_UST_DIZIN/aura" \
  --expect-active "$YENI_SHA256" --expect-previous "$ESKI_SHA256"
```

Araç önceki kurulu paketi tekrar doğrular ve yalnız sonraki başlatmayı
seçer. Mevcut süreç ya da servis durdurulmaz/başlatılmaz. Aynı kontrol
kaydıyla ikinci kez geri dönülemez; tekrar geçiş için yeni bir komut
gerekir. Sonraki `start` için eski bağımsız özeti ver. Birim dosyası
hazırladıysan, eski özete sabitlenmiş yeni bir hizmet tanımı hazırlamalısın.
Bu yalnız uygulama paketinin geri alınmasıdır: veri dizinlerine,
PostgreSQL'e, Ollama modeline ve canlı Oracle servisine dokunmaz.

Yeni CLI eski v1 kurulum kayıtlarını okuyabilir; onlarda kontrollü geçişe
ait önceki sürüm bulunmaz. Gerekirse iki güvenilir kimliği bilerek eski
`activate` yöntemini kullan. Eski CLI'lar kontrollü v2 kaydını okumaz;
uygulamayı önceki sürüme döndürürken de güncel güvenilir operatör CLI'ını
kullan.

### Hizmeti sisteme dokunmadan hazırlama

`stage-unit`, seçili özel kurulumun bağımsız paket özetini yeniden doğrular
ve bir **kullanıcı servisi** dosyası hazırlar. Dosyayı aynı Linux servis
hesabına ait 0700 izinli ayrı bir dizinde, önceden yokken üret. Kullanılan
güvenilir Python ortamı, Core bağımlılıkları, yerel Ollama ve iptal edilebilir
v1 cihaz kayıt dosyası hazır olmalı. Servis yollarını boşluksuz düz ASCII adlarla oluştur.

```sh
python -IB /YOL/GUVENILIR/oci_a1_install_pair.py stage-unit \
  --prefix "$OZEL_UST_DIZIN/aura" --index-sha256 "$ADAY_SHA256" \
  --target "$OZEL_SERVIS_DIZINI/aura-paired.service" \
  --cert /guvenli/tls.crt --tls-key /guvenli/tls.key \
  --devices /guvenli/devices.json --model qwen3:4b-instruct-2507-q4_K_M

systemd-analyze --user verify "$OZEL_SERVIS_DIZINI/aura-paired.service"
```

Araç dosyayı sisteme kopyalamaz, systemd'yi çağırmaz, servisi etkinleştirmez
ve başlatmaz. Onaylı elle kurulumdan sonra kullanıcı servisi elle
başlatılabilir; oturum açılışında başlatma ayrıca etkinleştirilirse
`default.target` kullanılır. Doğrulama gerçek servis başlatması değildir. Dosya özel
TLS ve oturum dosyalarının yalnız yollarını içerir; anahtar değeri veya
kabul isteği eklemez. Açık özel ağ seçenekleri verilmedikçe Core, cihaz
geçidi ve Ollama 127.0.0.1 sınırında kalır. Onaylı elle kurulumdan önce
`start --check` ile gerçek yerel modeli ayrı ayrı sına.

Hazır olduktan sonra alt süreç beklenmeden kapanırsa servis hata
kodu 1 ile çıkar ve sınırlı sayıda yeniden başlatılabilir. Yönetilen
kurulumun seçili kimliği değişirse eski servis kaydı yeni sürüme dönmez;
başlangıç reddedilir ve otomatik tekrar yapılmaz. Sürüm seçimini onaylı
olarak değiştirince doğru özetle başka özel bir dizinde yeni dosya üret.
Geri dönüş için önce eski kurulu sürümü tekrar seç, sonra o sürüme
sabitlenmiş servis dosyasını kullan. Canlı servis geçişi ve AURA verisinin
geri yüklenmesi bu komutun dışında kalır.

### İsteğe bağlı: onaylı özel IPv4 ağından cihaz sohbeti

Varsayılan erişim yalnız aynı makinedir. Uygun güncel Core ve Web paketi
çiftiyle, sunucuda zaten atanmış **tek** RFC1918 IPv4 adresi üzerinden
cihaz arayüzüne bağlantı açmak için `start` veya `stage-unit` komutuna
bu iki seçeneği birlikte ekle:

```sh
--private-ip 10.42.7.12 --private-network 10.42.7.0/24
```

Bu değerler örnektir. Sunucu adresini içeren /24 veya daha dar bir ağ
kullan; uzak istemcinin gerçek bağlantı adresi de aynı ağda olmalıdır.
Geçit yalnız seçili IP üzerinde HTTPS dinler. Core, Ollama ve Owner
uçları 127.0.0.1'de kalır. Genel adres, geniş ağ, joker dinleme,
DNS adı, ters vekil ve iletilmiş vekil başlıkları desteklenmez.
`/cihaz` girişini, seçili IP ve portun **tam HTTPS adresinden** aç;
eski kök arayüzü bu kipte sunulmaz.

Aynı özel IP için IP SAN içeren bir TLS sertifikası, o sertifikaya
güvenen tarayıcı ve cihazlar, güncel v1 cihaz kayıt dosyası ve her
cihaz için ayrı süreli anahtar gerekir. Özel CA kullanıyorsan sunucunun
kabul kontrolüne `--trust-ca` ver ve cihazlarda güveni ayrıca kur.
Eski izin listesi ve süresi dolan/iptal edilmiş anahtarlar özel ağda
kabul edilmez. Özel dinleyici açılmadan önce çevrimdışı TLS denetimi
seçili IP'yi sertifikanın IP SAN alanında doğrular. Bu, telefonun veya
tarayıcının sertifikaya güvendiği anlamına gelmez. Ürün kamera, mikrofon
veya Owner yetkisi otomatik vermez.

İnternetten yönlendirme, genel port açma, güvenlik kuralı, VPN,
sertifika veya cihaz kurulumu otomatik yapılmaz. Özellikle Oracle
VCN adresine telefondan doğrudan erişim varsayılmaz: istemcinin o
onaylı özel ağa güvenli bir yolu olmalıdır. Bu ayar yalnız güvenilen
özel ağ içindir; internete yayımlamak veya paketleri ters vekile
çevirmek için kullanma. Cihazdan gerçek TLS ve sohbet kabulü ayrıca gerekir.

### İsteğe bağlı: kişisel görevleri yerel PostgreSQL'de sakla

Görev deposu varsayılan olarak kapalıdır; yerel dosya seçeneği `--tasks-dir`
ile açılır. Aynı hesaba bağlı cihaz
oturumlarının kişisel görevlerini ayrı PostgreSQL veritabanında tutmak
için (aynı anda dosya deposu seçmeden) `start` veya `stage-unit` komutuna
`--tasks-postgres-config /guvenli/aura-tasks-pg.json` ekle. Gateway bu
profille yalnız **127.0.0.1** üzerindeki PostgreSQL'e bağlanır. Bu seçenek
Core'un PostgreSQL profilini, sohbet hafızasını veya cihaz anahtar deposunu
taşımaz ya da değiştirmez. Oturum iptali yine v1 cihaz kayıt dosyasından
yapılır. Core'un mevcut kilitli `asyncpg` bağımlılığı gereklidir.

Yetkili PostgreSQL yöneticisi ayrı veritabanı ve dar bir giriş rolü
hazırlamalıdır. Örnekte adı `aura_device_tasks` olan role `CONNECT` yetkisi
ver, loopback `pg_hba.conf` kuralında `scram-sha-256` kullan ve parolayı
komut satırı geçmişine yazma. Uygulama rolüne tablo sahipliği, şema oluşturma,
Owner veritabanı erişimi veya yönetim yetkisi verme. Uygulamayı başlatmadan
önce yalnız o veritabanında aşağıdakini veritabanı yöneticisi olarak uygula:

```sql
CREATE SCHEMA aura_device;
REVOKE ALL ON SCHEMA aura_device FROM PUBLIC;
CREATE TABLE aura_device.tasks_v1 (
    account text NOT NULL CHECK (account ~ '^[a-z0-9][a-z0-9_-]{0,47}$'),
    id text NOT NULL CHECK (id ~ '^[0-9a-f]{32}$'),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 160 AND octet_length(title) <= 640),
    completed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (account, id)
);
REVOKE ALL ON TABLE aura_device.tasks_v1 FROM PUBLIC;
GRANT USAGE ON SCHEMA aura_device TO aura_device_tasks;
GRANT SELECT, INSERT, UPDATE, DELETE ON aura_device.tasks_v1 TO aura_device_tasks;
```

Kurulum dizininin dışında hizmet hesabına ait **0600** izinli, bağlantısız
normal JSON dosyasında `version: 1`, `port` (örneğin 5432),
`database`, `user` ve `password` alanlarını sakla. Yerel PostgreSQL
girişinin `database` ve `user` adları küçük ASCII harfle başlamalı;
küçük harf, sayı ve alt çizgi içerebilir. Parola için en az 24
karakterli güçlü ASCII değer kullan. Dosyaya adres ya da DSN yazılmaz.
Servis dosyası parolayı içermez. `stage-unit` şemaya bağlanmaz ve
kurulum yapmaz; normal başlangıç tabloyu ve izinleri salt okunur sınar.

Görevler geçit/istemci yeniden başladığında veritabanında kalır.
Görev işlemleri canlı cihaz anahtarından türetilen hesaba bağlıdır;
hesap başına 64 kayıt sınırı vardır. Yazmalar işlem onayından hemen
önce cihaz anahtarını yeniden denetler; farklı dosya ve veritabanı
sistemleri arasında mutlak atomik iptal garanti edilmez. Mevcut dosya deposundan otomatik
geçiş yapılmaz. Dosya tabanlı cihaz JSON yedeği PostgreSQL görevlerini içermez.
Aşağıdaki ayrı işlem tek bir hesap içindir. Tüm veritabanını kendi
onaylı `pg_dump` ve geri yükleme sürecinle ayrıca koru.
Uygulama paketi geri alındığında veritabanına dokunulmaz.

### Bir PostgreSQL görev hesabını yedekle ve boş hesaba geri yükle

Yetkili operatör, özel PostgreSQL bağlantı dosyasını ve v1 cihaz
kaydındaki **sunucu hesap kimliğini** açıkça belirtir. Yalnız
`aura_device.tasks_v1` tablosunun o hesaba ait en fazla 64 kaydı
kopyalanır. Yedek; cihaz anahtarları, oturum verisi, sohbet veya
veritabanı parolası içermez. Görev metni şifrelenmez; 0700 izinli
özel dizin altında daha önce bulunmayan bir dosya seç:

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py backup-postgres \
  --config /guvenli/kaynak-tasks-pg.json --account "$AURA_CIHAZ_HESABI" \
  --target "$OZEL_UST_DIZIN/gorevler-pg.json"
```

Kaynak rolü için tablo okuma yeterlidir. Çıkan `fingerprint` değerini
özel ve bağımsız bir kayıtta sakla. Hazır şemalı, başka bir yerel
PostgreSQL veritabanına yalnız aynı hesap kimliğiyle geri yükle:

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py restore-postgres \
  --config /guvenli/hedef-tasks-pg.json --account "$AURA_CIHAZ_HESABI" \
  --source "$OZEL_UST_DIZIN/gorevler-pg.json" \
  --expected-fingerprint "$GUVENILEN_PG_YEDEK_OZETI"
```

Hedef rolünün aynı tabloda okuma ve ekleme izni olmalı. İşlemden
önce özet ve hesap eşleşmesi doğrulanır. Hedefte o hesaba ait bir
kayıt bile varsa hiçbir şey yazılmaz. Geçit ile aynı yazma kilidini
kullanır; kayıtlar tek işlemde eklenir ve var olan hiçbir satır
güncellenmez ya da silinmez. Kimlikler, tamamlanma durumları ve
sıralama zamanları korunur. Başka hesaplar taşınmaz veya değiştirilmez.
Bu işlem canlı geçidi hedefe yönlendirmez, anahtar üretmez, Oracle'da
kurulum veya veri tabanı geri dönüşü yapmaz.

### PostgreSQL görev yedeğini anahtarla şifrele

Mevcut JSON biçimi geriye dönük uyumluluk içindir ve şifreli değildir.
Gerçek kişisel görev yedeği için yeni **.auraenc** hedefi ve ayrı bir
256 bit anahtar kullan. Anahtar dizinini yedek dizininden ayrı, hizmeti
çalıştıran operatöre ait 0700 izinle oluştur. Anahtar dosyası varsa aşağıdaki
komut üzerine yazmaz:

```sh
(umask 077; set -C; openssl rand 32 > "$OZEL_ANAHTAR_DIZINI/gorev-yedek.key")
```

Anahtar ham 32 bayttır, metin/parola değildir ve 0600 izinli kalmalıdır.
Terminale, servis birimine, tarayıcıya, görev veritabanına veya yedek
paketine kopyalama. Anahtarı yedekten ayrı, erişim denetimli ve güvenli
bir kurtarma yerinde sakla; kaybedilirse şifreli dosya geri açılamaz.
Anahtarı değiştirmek eski yedeklere uygulanmaz; eski anahtarın güvenli
kurtarma kopyası gerekir. Aynı anahtar ve şifreli yedeği aynı yerde paylaşma.

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py backup-postgres \
  --config /guvenli/kaynak-tasks-pg.json --account "$AURA_CIHAZ_HESABI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/gorev-yedek.key" \
  --target "$OZEL_UST_DIZIN/gorevler-pg.auraenc"

python -IB /YOL/GUVENILIR/oci_a1_device_state.py restore-postgres \
  --config /guvenli/hedef-tasks-pg.json --account "$AURA_CIHAZ_HESABI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/gorev-yedek.key" \
  --source "$OZEL_UST_DIZIN/gorevler-pg.auraenc" \
  --expected-fingerprint "$GUVENILEN_SIFRELI_YEDEK_OZETI"
```

AES-256-GCM her yedek için işletim sisteminden yeni rastgele nonce alır
ve sürümlü zarfı doğrular. Yedekleme aracı geçici dosyaya da yalnız
şifreli baytları yazar; açık görev metni yedek olarak diske yazılmaz.
Şifreli dosyanın çıktıda verilen özetini ayrı güvenilir kayda koy.
Geri yükleme anahtarı, özet veya hesap uyuşmazsa uygulama veritabanına
yazmaz; mevcut görevlerin üzerine yazmaz. Bu yalnız yedek dosyasını
korur. PostgreSQL diski, bellek, varsa işletim sistemi takası,
cihaz oturumları, kayıtlı sohbet ve tam sistem yedeği ayrı kapsamdadır.

### İsteğe bağlı: açıkça kaydedilen sohbet parçalarını PostgreSQL'de sakla

`start` veya `stage-unit` komutuna
`--saved-chat-postgres-config /guvenli/aura-clips-pg.json` eklenirse
`/cihaz` içindeki **Bu konuşma parçasını kaydet** işlemi kayıtları
aynı v1 hesabının yerel PostgreSQL tablosuna yazar. Bu seçenek
`--saved-chat-dir` ile birlikte kullanılmaz. Görev deposu ayrıdır.
Hiçbir sohbet kendiliğinden kaydedilmez veya bir sonraki konuşmaya
eklenmez. Yalnız açıkça seçilen tek kayıt o istekte alıntı olarak
kullanılır; aynı hesaba ait farklı geçit ve cihaz anahtarları aynı
kayıtları görebilir. Başka hesaplar ve iptal edilmiş anahtarlar göremez.

Özel 0600 bağlantı dosyası görev PostgreSQL seçeneğiyle aynı sabit
`version`, `port`, `database`, `user`, `password` biçimini kullanır.
Bağlantı yalnız 127.0.0.1'edir. Operatör önceden ayrı SCRAM giriş rolüne
`CONNECT`, aşağıda tanımlanan tabloya da yalnız okuma/ekleme/silme
yetkisi vermelidir. Güncelleme/şema oluşturma yetkisi verilmez.
Veritabanı yöneticisi, hedef veritabanında:

```sql
CREATE SCHEMA IF NOT EXISTS aura_device;
REVOKE ALL ON SCHEMA aura_device FROM PUBLIC;
CREATE TABLE aura_device.saved_clips_v1 (
    account text NOT NULL CHECK (account ~ '^[a-z0-9][a-z0-9_-]{0,47}$'),
    id text NOT NULL CHECK (id ~ '^[0-9a-f]{32}$'),
    message text NOT NULL CHECK (octet_length(message) BETWEEN 1 AND 4000),
    answer text NOT NULL CHECK (octet_length(answer) BETWEEN 1 AND 12000),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (account, id)
);
REVOKE ALL ON TABLE aura_device.saved_clips_v1 FROM PUBLIC;
GRANT USAGE ON SCHEMA aura_device TO aura_device_clips;
GRANT SELECT, INSERT, DELETE ON aura_device.saved_clips_v1 TO aura_device_clips;
```

Hesap başına en fazla 24 kayıt; alıntı için mevcut 8 KiB sınırı geçerlidir.
Dosyadan otomatik veri geçişi yoktur. JSON yedeği ve önceki
`backup-postgres` görev komutu bu tabloyu içermez. Açıkça kaydedilmiş
sohbet parçaları için aşağıdaki ayrı şifreli komutu kullan.
Core ve Owner yolları değişmez.

### PostgreSQL'deki kayıtlı sohbeti şifreli dosyadan kurtar

Yalnız bir v1 hesap kimliğine ait, elle kaydedilmiş sohbet parçaları
kapsamdadır; görev, tarayıcı anahtarı, geçmişin tamamı ve veritabanı
parolası dahil değildir. Anahtar, önceki görev yedeğinde olduğu gibi
yedek dosyasından ayrı 0700 izinli dizindeki tek bağlantılı, 0600 kipli,
ham 32 bayt dosyadır. Sohbet için ayrı sürümlü zarf, SHA-256 alanı ve
HKDF-SHA-256 ile ayrılmış AES-256-GCM anahtarı kullanılır. Görev dosyası
sohbet komutunda geçerli değildir. Sohbet yedeğinin açık JSON biçimi yoktur.

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py backup-postgres-clips \
  --config /guvenli/kaynak-clips-pg.json --account "$AURA_CIHAZ_HESABI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/sohbet-yedek.key" \
  --target "$OZEL_UST_DIZIN/sohbet-pg.auraenc"

python -IB /YOL/GUVENILIR/oci_a1_device_state.py restore-postgres-clips \
  --config /guvenli/hedef-clips-pg.json --account "$AURA_CIHAZ_HESABI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/sohbet-yedek.key" \
  --source "$OZEL_UST_DIZIN/sohbet-pg.auraenc" \
  --expected-fingerprint "$GUVENILEN_SOHBET_YEDEK_OZETI"
```

Çıktıdaki özeti ve anahtarın kurtarma kopyasını ayrı güvenli yerlerde
tut. Yalnız aynı hesap kimliğine, gerekli tablo hazırsa ve o hesabın
hiç kaydı yoksa tek PostgreSQL işlemiyle ekleme yapılır. Parçaların
kimliği, içeriği ve zamanı korunur; hiçbir satır silinmez veya
güncellenmez. Yedekleme rolüne tablo okuma, geri yükleme rolüne
okuma ve ekleme yeterlidir (ayrıca bağlantı ve şema erişimi gerekir).
Geçit, hesap veya model bağlantısını değiştirmez. Geri gelen kısım
kendiliğinden modele gönderilmez; kullanıcı daha sonra bir istekte
tek bir parçayı açıkça seçerse kullanılır.

### Bir hesap için görevleri ve kaydedilmiş sohbetleri birlikte kurtar

Aynı yerel PostgreSQL **veritabanında** iki cihaz tablosu da kuruluysa,
tek şifreli dosya ile bir v1 hesabının görev ve elle kaydedilmiş sohbet
parçalarını birlikte taşı. Başka veritabanlarına dağılmış iki tabloyu
bu araç tek işlem gibi ele almaz. Üretim geçidi için mevcut ayrı
rolleri değiştirme. Ayrı operatör rolüne kaynakta iki tablo için
`SELECT`, hedefte iki tablo için `SELECT, INSERT` ve gerekli bağlantı
ve şema erişimini ver. Rolün DDL, `UPDATE`, `DELETE` veya Owner
yetkisine ihtiyacı yoktur.

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py backup-postgres-device \
  --config /guvenli/kaynak-cihaz-kurtarma-pg.json --account "$AURA_CIHAZ_HESABI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/cihaz-kurtarma.key" \
  --target "$OZEL_UST_DIZIN/cihaz-pg.auraenc"

# Aktarımdan sonra, veritabanına bağlanmadan kurtarma dosyasını sınamak için:
python -IB /YOL/GUVENILIR/oci_a1_device_state.py verify-postgres-device \
  --account "$AURA_CIHAZ_HESABI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/cihaz-kurtarma.key" \
  --source "$OZEL_UST_DIZIN/cihaz-pg.auraenc" \
  --expected-fingerprint "$GUVENILEN_CIHAZ_PG_OZETI"

python -IB /YOL/GUVENILIR/oci_a1_device_state.py restore-postgres-device \
  --config /guvenli/hedef-cihaz-kurtarma-pg.json --account "$AURA_CIHAZ_HESABI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/cihaz-kurtarma.key" \
  --source "$OZEL_UST_DIZIN/cihaz-pg.auraenc" \
  --expected-fingerprint "$GUVENILEN_CIHAZ_PG_OZETI"

# Cihazları hedefe bağlamadan önce, ayrı SELECT yetkili rolle:
python -IB /YOL/GUVENILIR/oci_a1_device_state.py check-postgres-device \
  --config /guvenli/hedef-cihaz-okuma-pg.json --account "$AURA_CIHAZ_HESABI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/cihaz-kurtarma.key" \
  --source "$OZEL_UST_DIZIN/cihaz-pg.auraenc" \
  --expected-fingerprint "$GUVENILEN_CIHAZ_PG_OZETI"
```

Çevrimdışı doğrulama güvenilir özeti, anahtarı, zarfı ve beklenen
hesaba ait kayıtların biçimini aynı geri yükleme kurallarıyla kontrol
eder. İçerik yerine yalnız kayıt sayıları ve doğrulama durumunu gösterir.
PostgreSQL bağlantı dosyası gerekmez; hedefin boş veya yazılabilir
olduğunu kanıtlamaz. Güvenilir özeti kaynaktaki yedekleme makbuzundan
ayrı bir kanaldan al; alınan dosyadan yeniden üretip güvenme.

Mevcut birleşik yedeğin anahtarını veritabanına bağlanmadan değiştirmek
için `rotate-postgres-device-key` kullan. Yeni 32 bayt rastgele anahtarın
0600 izinli dosyası, her iki yedek dizininden ayrı özel bir dizinde olmalı.

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py rotate-postgres-device-key \
  --account "$AURA_CIHAZ_HESABI" \
  --source "$OZEL_UST_DIZIN/cihaz-pg.auraenc" \
  --expected-fingerprint "$GUVENILEN_CIHAZ_PG_OZETI" \
  --encryption-key-file "$OZEL_ANAHTAR_DIZINI/cihaz-kurtarma.key" \
  --new-encryption-key-file "$OZEL_ANAHTAR_DIZINI/yeni-cihaz-kurtarma.key" \
  --target "$OZEL_UST_DIZIN/cihaz-pg-yeni.auraenc"
```

Yeni makbuzdaki özeti ve yeni anahtarı kullanarak `verify-postgres-device`
çalıştır. Eski arşiv değişmez; yeni arşiv de var olan bir dosyanın üzerine
yazılmaz. Anahtar yenilemesi eski anahtarla açılabilen eski kopyaları iptal
etmez; onları ayrı bir saklama kararıyla yönet.

`check-postgres-device` aynı hesabın geri dönmüş görevlerini ve sohbetlerini
salt okunur, ortak bir PostgreSQL anlık görünümünde zarfla karşılaştırır.
Kimlik, zaman, görev durumu ve içerik eşleşirse `target_matches_backup`
döner; yalnız sayıları ve özeti gösterir. Çıkış kodu 3 uyuşmazlık, 2
doğrulama veya bağlantı hatasıdır. Boş yedeğin boş hedefle eşleşmesi
yazma yapıldığını kanıtlamaz. Bu adım cihazları yeniden bağlamaz, veri
yazmaz; fark varsa cihaz erişimini açmadan nedeni incele. Uyum, kontrol
anındaki görünüm içindir; daha sonraki değişiklikleri engellemez.

Her iki tablo aynı tutarlı anlık görünümden okunur. Aynı hesap için
hedefte iki tablo da boş olmalı. Var olan kayda dokunulmaz; iki grubun
yazımı tek PostgreSQL işlemidir, birinde hata olursa diğeri de yazılmaz.
Çıktı iki grubun sayısını ve dosya özetini gösterir. Ayrı modlarla
karışmayan, kendine ait bir AES-256-GCM zarfı kullanılır; açık dosya
yazılmaz. 32 bayt ham anahtarı ve güvenilir özeti yedekten ayrı koru.

Kapsama oturum kayıtları, tarayıcı anahtarları, veritabanı parolaları,
otomatik sohbet geçmişi, model ve Core depoları girmez. Araç canlı
geçidi, Oracle'ı veya model bağlantısını değiştirmez. Geri gelen
sohbetler ancak kullanıcı açıkça seçerse modele aktarılır.

### Dosya tabanlı cihaz kayıtlarını PostgreSQL'e taşı

Var olan AURA cihaz görevlerini ve elle kaydedilmiş sohbetleri yeni
PostgreSQL kurulumuna taşımak için eski geçidin v1 hesap kimliğini ve
iki özel kayıt dizinini kullan. Önce eski geçide yeni kayıt girişini
durdur. Komut iki dizini aynı sırada kilitler, yalnız seçilen hesabın
kayıtlarını okur ve aynı PostgreSQL kurtarma biçiminde tek şifreli dosya
üretir. Eski veriler değiştirilmez; PostgreSQL bağlantısı, görev/sohbet
anahtarları, tarayıcı oturumları veya Owner anahtarı aktarılmaz. İki
kaynak dizin de zorunludur, ancak seçilen hesabın gruplarından biri
boş olabilir. İki grup da boşsa dosya üretmez. Özgün kimlikler, içerik,
görev durumları ve her listenin sırası korunur. Eski dosya biçiminde
oluşturma tarihi bulunmadığından tarih alanı dışa aktarım sırasında
listenin sırasına uygun olarak oluşturulur.

```sh
python -IB /YOL/GUVENILIR/oci_a1_device_state.py export-file-device-for-postgres \
  --tasks-dir "$ESKI_OZEL_GOREV_DIZINI" --saved-chat-dir "$ESKI_OZEL_SOHBET_DIZINI" \
  --account "$AURA_CIHAZ_HESABI" --encryption-key-file "$OZEL_ANAHTAR_DIZINI/cihaz-kurtarma.key" \
  --target "$OZEL_UST_DIZIN/aktarim.auraenc"
```

Makbuzdaki güvenilir özeti ayrı kanaldan taşı. Yukarıdaki
`verify-postgres-device` komutuyla dosyayı çevrimdışı doğrula ve aynı
hesap adıyla `restore-postgres-device` kullan. Hedefin iki tablosunda
da bu hesap boş olmalı; ekleme atomiktir. Yeni geçide geçmeden önce
iki cihaz anahtarıyla aynı görev durumlarını ve sohbet sırasını açıp
kontrol et. Geçit ayarlarını bu komut değiştirmez. Geri dönüş için eski
dizinleri ve eski kurulum ayarlarını ayrıca koru.

### İsteğe bağlı: cihaz sohbetindeki Türkçe yanıtı sesli dinle

Cihaz sohbeti varsayılan olarak sessizdir. Kurulu paket `start` veya
`stage-unit` komutuna `--device-piper-config /guvenli/cihaz-piper.json`
eklediğinde, uyumlu v1 cihaz oturumları kendi tamamlanmış kısa yanıtlarını
açıkça dinleyebilir. Mikrofon izni veya arka plan dinleme açılmaz.
Arka uç başka metinleri, kayıtları veya başka bir cihazın yanıtını
seslendirmez. Son tamamlanan yanıtın yalnızca özeti, oturuma özel
bellekte beş dakika tutulur ve yeni istekle geçersiz hale gelir.

Güvenilir Core çalıştırıcısında uyumlu Piper bağımlılıkları ayrı
kurulmuş olmalı (`piper-tts==1.9.1` ile doğrulandı). Paired cihaz kipi,
yerel ses modelini iki işlem parçacığıyla hazırlar ve yalnız sabit bir
Türkçe deneme sözünü ses çıkarmadan ısıtır. Modeli ve
yapılandırmasını lisansını inceleyerek kendin edin; paket bunları
indirmez veya içermez. Aynı çalıştırma hesabına ait 0600 kipli,
normal ve mutlak yol üzerinden erişilen örnek yapılandırma:

```json
{
  "version": 1,
  "model_path": "/guvenli/tr_TR-ses.onnx",
  "model_sha256": "<güvenilen 64 haneli SHA-256>",
  "config_path": "/guvenli/tr_TR-ses.onnx.json",
  "config_sha256": "<güvenilen 64 haneli SHA-256>"
}
```

İki ses dosyası da aynı hesaba ait, bağlantısız, grup ve diğer
kullanıcılarca yazılamayan ve güvenli dizinlerde olmalı. Başlatmada ses
doğrulanamadıysa metin sohbeti çalışır ama ses sunulmaz. Türkçe
Piper ayrı, sadece seslendirme yetkili MCP akışından çağrılır;
Core/Ollama/Owner ağ kapsamı genişlemez. Bu seçenek uyandırma kelimesi,
mikrofon aktarımı, fiziksel cihaz veya canlı Oracle kabulü değildir.

### İsteğe bağlı: kısa bir Türkçe kaydı mesaj taslağına dönüştür

`start` veya `stage-unit` komutuna
`--device-whisper-config /guvenli/cihaz-whisper.json` eklenirse uyumlu v1
cihaz oturumları bir ses dosyasını seçip **Yazıya çevir** komutunu verebilir.
Kayıt tek kanallı, 16 kHz, 16 bit PCM WAV biçiminde ve en çok 15 saniye
olmalıdır. Mikrofon izni verilmez, kayıt kendiliğinden gönderilmez ve
metne çevrilen içerik sohbeti veya hafızayı değiştirmez. Kullanıcı metni
düzenleyip ayrıca gönderebilir. Ayar bulunmazsa yazılı sohbet eskisi gibi
çalışır.

Core'un kilitli `faster-whisper` bağımlılıklarını aynı güvenilir Python
ortamında kur. Pakete model ekleme. Kullanacağın yerel, çok dilli
CTranslate2 modelinin sürümünü ve lisansını ayrıca doğrula; çalıştırıcı
gerekli dosyaları internetten indirmez. Aynı çalıştırma hesabına ait
0600 kipli özel ayar dosyasının örneği:

```json
{
  "version": 1,
  "model_dir": "/guvenli/whisper-modeli",
  "sha256": {
    "config.json": "<güvenilen 64 haneli SHA-256>",
    "model.bin": "<güvenilen 64 haneli SHA-256>",
    "tokenizer.json": "<güvenilen 64 haneli SHA-256>",
    "vocabulary.txt": "<güvenilen 64 haneli SHA-256>"
  }
}
```

Bu seçenek sadece açıkça seçilen dosyayı Türkçe olarak çözer. Uyandırma
kelimesi, canlı mikrofon, fiziksel cihaz veya canlı Oracle kabulü değildir.

### İsteğe bağlı: cihaz sohbetinde kısa mikrofon kaydı

Kurulu ürünün `start` veya `stage-unit` komutuna
`--device-whisper-config /guvenli/cihaz-whisper.json` ile birlikte
`--device-microphone` ekle. Bu ikinci seçenek varsayılan olarak kapalıdır.
Mikrofon izni yalnızca doğrulanmış HTTPS `/cihaz` sayfasına açılır;
kameraya, konuma ve diğer sayfalardaki mikrofona izin verilmez.
Kayıt düğmesi yalnız yetkili cihaz oturumunda, yerel Whisper hazırsa
görünür. Tarayıcı izni ayrıca gerekir.

Açıkça başlattığın kısa kayıtta **Durdur ve yazıya çevir**, önce
mikrofonu kapatır, sonra kaydı geçide gönderir. **Kaydı durdur** veya
süre sınırına ulaşmak, kaydı yalnız bu cihazda tutar. Çeviri başarısız
olursa kaydı tekrar dönüştürebilirsin. Çevrilen metni ayrıca inceleyip
göndermen gerekir. Arka planda dinleme ve “Hey AURA” uyandırma bu
seçeneğe dahil değildir. Fiziksel telefon ve canlı Oracle kurulumu
ayrıca doğrulanmalıdır.

Aynı ekranda **Tek adımda sesli sohbet** ayrıca açılırsa, yalnızca boş
mesaj taslağı ve seçili alıntı yokken **Kaydı sohbete gönder** düğmesi
kullanılabilir. Bu açık seçim mikrofonu kapatır, kaydı yerel
Whisper'a gönderir ve geçerli metni inceleme adımı olmadan tek bir sohbet
isteği olarak iletir. Normal dönüştürme ve dosya seçimi hâlâ inceleme
gerektirir. Süre sona erince veya sadece durdurunca otomatik gönderim yoktur.
**Çevirmeyi durdur** işlemi sohbet isteği başlamadan önce zinciri keser;
istek başladıktan sonra **Yanıtı durdur** beklemeyi bitirir, gönderilmiş
isteği geri alamaz. Anahtar değişince veya sayfa gizlenince doğrudan kip
kapanır. Konuşma otomatik kaydedilmez. Sesli yanıt için aşağıdaki ayrı
okuma seçeneğini etkinleştir; tarayıcı gerekiyorsa yeniden dokunmanı ister.
Bu sesli gönderimde modelden kısa, doğal Türkçe bir cümle istenir. Yetkili
mikrofonlu geçit yalnız bu istekte kapalı `voice_short` seçeneğini kabul eder;
Ollama'ya düşünme kapalı ve en fazla 48 çıktı belirteci iletilir. Mevcut
zaman sınırı değişmez. Model açık bir tamamlanma bildirmezse kısmi yanıt
seslendirilmez ve sohbet taslağı yeniden incelenebilir. Yazılı sohbetin
yanıt biçimi ve sınırları değişmez.
**Basılı tut ve konuş** aynı izinli konuşma zincirini tek hareketle açar.
Düğmeye bas ve mikrofonun açık olduğu yazınca konuş. Mesajı göndermek için
düğmenin üzerinde bırak. Kayıt düğme basılıyken cihazdan çıkmaz. Düğme
dışında bırakmak, Esc, sekme/odak kaybı, izin/anahtar değişikliği ve 15
saniyelik sınır kaydı göndermez. Çok kısa basışlar da gönderilmez.
Klavye için **Mikrofonu başlat** ve ardından **Kaydı sohbete gönder**
akışı kullanılmaya devam eder.

Bu kip sürekli dinleme ya da uyandırma kelimesi değildir.


Piper ile sesli yanıt etkinse, `/cihaz` sayfasında **Yeni yanıtları sesli
oku** seçeneği kullanılabilir. Varsayılan olarak kapalıdır; yeniden yükleme
veya cihaz anahtarı değişikliği seçimi sıfırlar. Yalnız açıkça gönderilen
yeni mesajın tamamlanmış kısa yanıtı okunur; taslak, eski konuşma veya yarım
yanıt okunmaz. Tarayıcı otomatik oynatmayı engellerse kullanıcı hazır sesi
elle başlatabilir. Sesli okumayı kapatmak, durdurmak veya mikrofon kaydını
başlatmak sürmekte olan otomatik okumayı keser.

### İsteğe bağlı: kısa ses yanıtı için ayrı yerel model

Cihaz mikrofonu zaten kurulmuşsa ve küçük bir model Türkçe kısa
yanıtlarda kabul testini geçiyorsa, kurulu çiftin `start` veya `stage-unit`
komutuna aşağıdaki iki seçeneği birlikte ekle:

```sh
--device-voice-model qwen2.5:0.5b --device-voice-model-sha256 <güvenilen-64-haneli-SHA-256>
```

Etiket örnektir, kalite önerisi değildir. Özet, aynı loopback Ollama
sunucusunun `/api/tags` listesindeki tam model manifest özetidir;
yalnızca güvenilen kaynaktan daha önce yüklenmiş yerel bir modele ait
olmalıdır. Model otomatik indirilmez. Gönderimden önce etiketin tekil
olduğu, özetin eşleştiği ve sağlayıcının modeli yerel tamamlama modeli
olarak bildirdiği kontrol edilir. Etiket değişmişse veya model
kullanılamıyorsa kısa ses yanıtı başarısız olur; başka modele
sessizce geçilmez. Normal yazılı sohbet farklı bir model kullanmaya devam
eder. İki seçenek de yoksa kısa ses yanıtında mevcut model kullanılır.

İlk ses isteğinin modeli diskten beklememesi için ayrıca
`--preload-device-voice-model` eklenebilir. Bu, açılışta yalnızca yerel
Ollama'ya model yükletir ve çalışır modelin manifest özetini yeniden
doğrular; konuşma üretmez ve kullanıcı verisi göndermez. Model
yüklenemezse eşleşen çift hazır sayılmaz. Operatör çıktısındaki
`device_voice_model_preload=verified_local_resident_at_start` sadece açılış
anını doğrular. Beş dakikalık yerleşiklik istenir; Ollama bellek baskısı
nedeniyle daha erken boşaltabilir. Bu seçenek yazılı modelin
`--local-chat-preload-sha256` seçeneğiyle birlikte kullanılamaz. Gerekiyorsa
mevcut `--timeout` değerini açılış yükleme süresine göre yükselt.

Bu ayar istemciye model seçme yetkisi vermez. Mikrofon iznini, 48
belirteç sınırını, istek zaman sınırını, tamamlanmadan seslendirmeme
kuralını veya Core/Ollama/Owner ağ sınırlarını değiştirmez. Modelin
yüklenmesi ya da küçük olması, tek başına gecikme veya Türkçe kalite
kabulü sayılmaz.

### İsteğe bağlı: seçilen ürün fotoğrafını yerelde açıkla

GPU olmadan desteklenen gündelik nesneleri Türkçe etiketlemek için
[OpenCV Zoo NanoDet 416](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/object_detection_nanodet)
(Apache 2.0) kipini seç. AURA'nın ayrı Python ortamında mevcut kilitli NumPy'yi
koruyarak [opencv-python-headless 5.1.0.95](https://pypi.org/project/opencv-python-headless/5.1.0.95/#files)
Linux wheel'ini kur. Paket ve ONNX varlığı AURA dağıtımına gömülmez.
Sunucunun çalıştırma hesabına ait özel bir dizinde, kaynağı sabitlenmiş
`object_detection_nanodet_2022nov.onnx` varlığını doğrula:

```text
OpenCV Zoo commit: 48b10fa505aeb51fbd127fc60a5c660040e823b7
ONNX SHA-256: 4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186
```

`start` veya `stage-unit` için `--device-vision-config /guvenli/cihaz-gorsel.json`
kullan. Aynı çalıştırma hesabına ait 0600 kipli özel dosya:

```json
{"version":2,"model_path":"/guvenli/object_detection_nanodet_2022nov.onnx","model_sha256":"4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186"}
```

Daha yüksek CPU ve bellek maliyetini kabul ediyorsan
[OpenCV Zoo YOLOX 640](https://github.com/opencv/opencv_zoo/tree/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/object_detection_yolox)
(Apache 2.0) kipini ayrıca seçebilirsin. Aynı OpenCV sürümü kullanılır.
35.858.002 baytlık model aynı sabit upstream commit'ten gelir; indirme
ve çalışma zamanı değişikliği kendiliğinden yapılmaz:

```json
{"version":3,"model_path":"/guvenli/object_detection_yolox_2022nov.onnx","model_sha256":"c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"}
```

YOLOX yalnız sabit Türkçe ürün etiketlerini kullanır. Seçilen bölgede
birbirinden ayrı ve güveni yeterli farklı ürün türleri bulunursa, en fazla
altı türün yaklaşık konumunu seçilen bölgeye göre bildirir. Aynı tür bir kez
listelenir; sayı, tam koordinat ve desteklenmeyen sınıflar açıklanmaz.
Birden fazla güvenilir sonuç yoksa önceki tek etiket/sonuç yok davranışı
korunur. Bu bir hız, sayım veya doğruluk garantisi değildir.
NanoDet (`version: 2`) ve YOLOX (`version: 3`) arasında otomatik geçiş yoktur.

CPU kipi serbest metin üretmez, görseli Ollama'ya göndermez ve desteklenmeyen
veya düşük güvenli bir nesneye etiket vermez. Önceki Ollama görsel kipi
`{"version":1,"model":"<yerel model>","manifest_sha256":"<64 küçük hex>"}`
ile ayrıca seçilebilir; CPU kipi çalışmazsa Ollama'ya kendiliğinden
geçilmez. Genel metin sohbetinin yerel modeli iki kipte de ayrı kalır.
Özellik açılmadığında veya model kimliği doğrulanmadığında görsel analiz
kullanılamaz.

Yetkili `/cihaz` oturumunda PNG/JPEG seç veya işletim sistemi seçicisi
destekliyorsa tek ürün fotoğrafı çek. Önizleme cihazdan ayrılmaz. Ayrı
**Fotoğrafı incele** komutundan sonra en fazla 1024×1024 ve 2 MiB PNG geçer;
sunucu PNG'nin yapısını sınırlar ve metaveriyi çıkarır. Tarayıcı canlı
kamera akışına veya arka plan çekimine izin vermez. Görsel ve Türkçe nesne
açıklaması otomatik sohbet, görev veya hafıza kaydı oluşturmaz. Model
marka/model, kişi veya belge incelemesi için kullanılmaz. Sonuç tahmindir.
İlk incelemenin süresi seçilen kip ve CPU kapasitesine bağlıdır;
istek tek fotoğrafla ve zaman sınırıyla yönetilir.
Desteklenen masaüstü tarayıcısında aynı panelden bir uygulama penceresi
de seçilebilir. Onay kutusu tek kullanımlıktır; işletim sistemi seçicisinde
yalnız bir pencere, görüntü akışında yalnız bir video izi kabul edilir.
Tüm ekran, tarayıcı sekmesi, ses veya doğrulanamayan yüzey reddedilir. Alınan
tek kare için paylaşım hemen kapanır. Kare yalnız **Fotoğrafı incele** ile
mevcut yerel ürün tanımaya gider; otomatik gönderim, kayıt ve bilgisayar
kontrolü yoktur. Özel bilgi içeren pencereyi paylaşma. Seçici yoksa yerel
bir JPG veya PNG ekran görüntüsü seçebilirsin.

Dosyadan veya pencereden gelen görselin yalnız bir bölümünü incelemek için
kaynak üzerinde fareyle veya dokunarak alan seç; piksel alanları klavyeyle de
değiştirilebilir. **Bölgeyi önizle**, seçili alanı ayrı bir PNG olarak hazırlar.
Dışarıda kalan pikseller yeniden boyutlandırmadan önce çıkarılır. **Fotoğrafı
incele** yalnız gördüğün PNG'yi gönderir. Yeni alan seçmen, eski önizlemeyi
geçersiz kılar; yeniden önizleme olmadan gönderim yapılmaz.

İşletim sistemi kamera seçicisi ve fiziksel cihaz davranışı ayrı kabul
gerektirir. Geri alma: seçeneği kaldırarak önceki doğrulanmış üniteyi kullan;
anahtar, hafıza ve model deposu yerinde kalır.

**Sesli takip:** Tek adımda sesli sohbet açıkken tamamlanmış bir sesli yanıtı
“Sesli takip için seç” ile seç. Önizlemede önceki soru ve yanıtı kontrol et veya
alıntıyı kaldır. Yalnız sonraki açık sesli gönderimde bu tek kısa alıntı kullanılır;
yeniden seçmedikçe daha sonraki isteklere taşınmaz veya kayıt olarak saklanmaz.
