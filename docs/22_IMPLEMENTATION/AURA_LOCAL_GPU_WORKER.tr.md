# AURA yerel GPU çalışanı (tek metin isteği)

Linux/WSL2’de, daha önce **senin kurduğun yerel** GGUF modeline bir metin
isteği gönderir. Komut bir sunucu açmaz, uzak makineye bağlanmaz ve model
indirmez. Giriş noktası yeni bir AURA cihaz oturumu ya da Oracle’dan
gönderilen bir iş kanalı değildir. Kim yetkiliyse o yerel süreçte çalıştırır.

Ollama’nın yalnızca loopback dinlediğini ve yerel kullanım için
bulut erişiminin devre dışı olduğunu sen doğrula. Yüklediğin modelin
`ad:etiket` değerini ve Ollama model manifestinin SHA-256 değerini
**bağımsız güvenilir kurulum kaydından** al. Bu değer GGUF dosyasının
tek başına SHA-256 değeri değildir. Model değiştiğinde eski özetle
çağrı başarısız olur. Girdi standart girişten UTF-8 tek bir JSON
nesnesidir; gerçek istemi komut satırına veya terminal geçmişine yazma.

```bash
printf '%s\n' '{"message":"Türkçe ve tek cümleyle merhaba de."}' |
  python3 -B scripts/local_gpu_worker.py \
    --model aura-qwen:q4 --digest "$MODELIN_BAGIMSIZ_OLLAMA_SHA256_DEGERI" \
    --context 2048 --max-tokens 256 --min-vram-mib 256
```

Model henüz bellekte değilse ve sen yüklemek istiyorsan `--warmup` ekle.
Çalışan önce sabit modeli `/api/tags`’te ve gereken GPU bellek kullanımını
`/api/ps`’de doğrular. İstekten önce yeterli değer yoksa kullanıcı
metnini göndermez. Açık ısıtma yalnız boş bir konuşma gönderir ve
ardından kontrolü tekrarlar. Yanıttan sonra model özeti ve bellek
yeniden kontrol edilmeden standart çıkışa metin verilmez.

Başarılı çıkış UTF-8 JSON’dur: `ok`, `text`, `finish_reason` ve
`ollama_reported_gpu_mib`. `finish_reason: length` modelin çıktı
sınırına ulaştığını belirtir; metni tam kabul etme. Başarısız çağrı
standart çıkışa hiçbir şey yazmaz, standart hataya sabit bir açıklama
verir ve kod 2 ile biter. Çalışan oturum veya geçmiş tutmaz, araç
çağırmaz, yürütme komutu almaz. Çağıran süreç yanıtı veya istemi
kendi kararıyla kaydedebilir; stdout içeriği yerel kullanıcı verisidir.

`ollama_reported_gpu_mib` iki Ollama ölçümünün küçük olanıdır.
`ollama_reported_gpu_peak_sample_mib` ise giriş ve çıkışta alınan
iki ölçümün büyük olanıdır; çağrı sırasındaki gerçek tepe değildir.
Bu değerler tüm katmanların GPU’da çalıştığını, her tokenı veya donanımın
performansını doğrulamaz. Gerçek GPU ve Oracle bağlantısı
bu aşamada sınanmadı.

Kaynaklar: [Ollama çalışan modeller](https://docs.ollama.com/api/ps),
[Ollama metin çağrısı](https://docs.ollama.com/api/chat) ve
[boş sohbetle model yükleme davranışı](https://github.com/ollama/ollama/blob/main/server/routes.go).

## Kurulu GPU modelinin Türkçe kıyaslaması

`benchmark` üç sabit ve birbirinden bağımsız Türkçe soruyu yalnızca
önceden belleğe yüklenmiş yerel modele gönderir. Aynı makinede iki model
veya iki sınır profilini, aynı ayarlar ve aynı paket sürümüyle ayrı ayrı
ölçebilirsin. Kullanıcı metni, dosya veya stdin okumaz; model yanıtını
göstermez ve rapor dosyası oluşturmaz. Geçici iş dizini mevcut ve 0700,
ortak GPU kira dizininden ayrı olmalı:

```bash
is=$(mktemp -d)
python3 -B scripts/local_gpu_handoff.py benchmark --directory "$is" \
  --gpu-lease-dir "$ORTAK_GPU_KIRASI" \
  --model aura-qwen:q4 --model-sha256 "$MODELIN_BAGIMSIZ_OLLAMA_SHA256_DEGERI" \
  --context 2048 --max-tokens 64 --min-vram-mib 256 --max-vram-mib 6144 --timeout 90
rmdir "$is"
```

Komut eğitim ve çıkarımla aynı kirayı tutar; GPU meşgulse hiç Ollama
isteği göndermeden durur. Her sorunun öncesi ve sonrası model özeti, yüklü
bağlam ve Ollama'nın bildirdiği GPU belleği doğrulanır; herhangi bir
doğrulama veya zaman aşımı hatasında kısmi rapor ya da otomatik tekrar yok.
`request_ms` tek tamponlanmış Ollama çağrısının süresi, `total_ms` ise
kontroller dahil üç sorunun toplamıdır. `exact_expected_answers` yalnız
bu üç kısa sorunun katı eşleşme sayısıdır. Bu ölçüm, ilk token gecikmesi,
genel Türkçe kalitesi veya GPU katmanlarının tamamının kanıtı değildir.

## Yerel uygulama ve çalışan arasında tek iş teslimi

`local_gpu_handoff.py` hazırlama, açık çalıştırma ve sonuç okuma adımlarını
ayırır. Aynı yetkili Linux hesabındaki bir uygulama, yerel aracın beklediği
`{"message":"…" }` biçimindeki tek UTF-8 nesneyi standart girdiden hazırlar.
Komut istemi ekrana basmaz. Her iş için **yeni**, aynı hesaba ait ve 0700
izinli bir yerel dizin kullan; bunu ağ sürücüsüne veya eşitleme klasörüne
koyma. İş ve yanıtın kendisi dizinde açık metindir ve otomatik silinmez.
Uygulama yalnız onaylanan işin SHA-256 değerini çalıştırma adımına ayrı,
güvenilen kanaldan iletmelidir. Özet şifreleme veya başka bir Unix
hesabına yetki vermez.

```bash
is=$(mktemp -d)
# Örnekteki dosya: yalnız onaylanan tek mesajı içeren özel yerel girdi.
python3 -B scripts/local_gpu_handoff.py prepare --directory "$is" < "$ONAYLI_GIRDI"
python3 -B scripts/local_gpu_handoff.py run --directory "$is" \
  --request-sha256 "$ONAYLANAN_IS_SHA256" \
  --model aura-qwen:q4 --model-sha256 "$MODELIN_BAGIMSIZ_OLLAMA_SHA256_DEGERI"
python3 -B scripts/local_gpu_handoff.py read --directory "$is" \
  --request-sha256 "$ONAYLANAN_IS_SHA256" --result-sha256 "$DOGRULANAN_SONUC_SHA256"
```

`run` sonucu ve istemi ekrana dökmez, yalnız sonuç dosyasının özetini
verir. `read` sonucu göstermeden önce iki özeti birlikte kontrol eder.
Modeli, portu veya ısıtmayı iş dosyası seçemez. Aynı işin eşzamanlı
çalıştırılması ve mevcut sonuç üzerine yazma reddedilir; hata sonrasında
otomatik tekrar yoktur. Bu, aynı makinede ve aynı hesapta bir iş teslimi
yoludur; Oracle kuyruğu, ağ dinleyicisi, kimlik paylaşımı ve gerçek GPU
kabulü değildir.

Aynı GPU üzerinde Model Factory eğitimi ve yerel çıkarım yapıyorsan,
`run` komutuna eğitimin ve HTTPS çalışanın kullandığı **aynı** Linux
dizinini `--gpu-lease-dir "$ORTAK_GPU_KIRASI"` olarak ver. Dizin bu
hesaba ait 0700 izinli, iş dizininden ayrı ve Linux dosya sisteminde
olmalı. Kira meşgulse varsayılan olarak Ollama'ya bağlanmadan reddedilir;
`--gpu-wait-seconds 10` gibi bir seçenekle en fazla 30 saniye bekleyebilirsin.
Dizini kullanan süreç ölse bile mevcut çalışan bitene kadar iş ve ortak GPU
kilidini tutar. Bu, aynı kirayı kullanmayan süreçleri durdurmaz.

Yerel `run` için de `--context`, `--max-tokens`, `--min-vram-mib` ve
`--max-vram-mib` ayrı operatör seçenekleridir. Sonlu VRAM tavanıyla
`--warmup` kullanılamaz; modeli önce aynı bağlam boyutuyla yerelde yükle.

## Oracle ile ayrı Linux/WSL2 çalışanı arasında tek iş (isteğe bağlı)

İlk olarak yukarıdaki `prepare` adımıyla Oracle'daki özel bir dizinde
**yalnız onayladığın tek metin isteğini** hazırla. Sonra `local_gpu_exchange.py`
ile ayrı bir kısa ömürlü HTTPS kanalı kurabilirsin. Bu akış bir kuyruk veya
tarayıcı API'si değildir; çalışan yalnız operatör komutuyla bir defa bağlanır.
İki uç da yalnız 127.0.0.1 kullanır. Oracle'a erişmek için **senin önceden
yetkilendirdiğin, iki ucu da loopback'e sabitlenmiş SSH tüneli** gerekir.
AURA SSH çağırmaz, kullanıcı/anahtar kurmaz veya portu internete açmaz.

Her iş için iki uçta da ayrı, 0700 izinli dizinler kullan. Parola yöneticisi
ya da eşdeğer güvenilir ayrı bir kanaldan, tek kullanımlık 32 rastgele baytın
dolgusuz base64url kodlamasına `aura-gpu-` ön eki eklenmiş kanal anahtarını
iki uçta 0600 kipli normal dosyaya koy. AURA cihaz, Core veya Owner anahtarını
kullanma. İstek özetini ve bağımsız Ollama model özetini iki komuta güvenilir,
doğrulanmış kayıtlarından ver. Metni ya da kanal anahtarını argüman veya
terminal geçmişine koyma.

Oracle tarafında zaten hazırladığın, 127.0.0.1 için **IP SAN** içeren TLS
sertifikasını ve ayrı 0600 kipli anahtarını kullan. İstemcide sertifikaya
güvenilen CA'yı ve **sunucu yaprak sertifikasının DER SHA-256** değerini
ayrı güvenilir yoldan doğrulayarak al (PEM dosya özeti farklıdır):

```bash
openssl x509 -in "$SUNUCU_SERTIFIKASI" -outform DER | sha256sum
```

Onaylanmış örnek adımlar:

```bash
# Oracle/Linux, hazırlanan 0700 iş dizini; tek teklif, varsayılan 180 saniye.
python3 -IB scripts/local_gpu_exchange.py offer --directory "$ORACLE_IS_DIZINI" \
  --channel-port 18445 --channel-key-file "$ORACLE_KANAL_ANAHTAR_DOSYASI" \
  --cert "$SUNUCU_SERTIFIKASI" --tls-key "$SUNUCU_TLS_ANAHTARI" \
  --request-sha256 "$ONAYLI_IS_SHA" --model aura-qwen:q4 --model-sha256 "$OLLAMA_MODEL_SHA"

# Ayrı Linux/WSL2 çalışanında; önce onaylı tünelden 18445 → Oracle 127.0.0.1:18445.
# GPU_IS_DIZINI, mevcut fakat boş ve 0700 kipli olmalı.
# GPU_KIRA_DIZINI, bu GPU'ya başvuran bütün çalışanların ortak özel dizini.
python3 -IB scripts/local_gpu_exchange.py pull --directory "$GPU_IS_DIZINI" \
  --gpu-lease-dir "$GPU_KIRA_DIZINI" --min-vram-mib 256 \
  --channel-port 18445 --channel-key-file "$GPU_KANAL_ANAHTAR_DOSYASI" \
  --trust-ca "$GUVENILIR_CA" --server-cert-sha256 "$YAPRAK_DER_SHA" \
  --request-sha256 "$ONAYLI_IS_SHA" --model aura-qwen:q4 --model-sha256 "$OLLAMA_MODEL_SHA"
```

Tünelin yerel portu farklıysa `pull` komutuna Oracle tarafının gerçek
portunu `--offer-host-port` ile ver. `pull` sertifika zincirini ve aktarılan
yaprak özetini doğrulamadan anahtarı göndermez. Model ve Ollama portunu
uzak iş değil, yerel komut seçer. İş için iki uçta hesaplanan sonuç özeti
eşleşir; doğrulanmış sonucu okumak için Oracle iş dizininde yukarıdaki
`local_gpu_handoff.py read` komutunu kullan. Her iki özel dizinde kayıtlar
açık metindir ve kendiliğinden silinmez. İş hatalı ya da sonuç belirsizse
otomatik tekrar yok; oluşturulmuş yerel sonucu incele ve yeniden veri
göndermeden önce ayrı karar ver. Kanal kapanınca anahtarı başka işte kullanma.

TLS + tek istek/tek sonuç CLI akışı kontrollü yerel Ollama uç noktasıyla
sınandı; gerçek Oracle tüneli ve fiziksel GPU ölçümü yapılmadı. Sonuçta GPU
belleği yine Ollama'nın bildirimidir, donanım doğrulaması değildir.

### Ağ kesilirse mevcut sonucu kurtarma

Çalışan `result.json` dosyasını oluşturduysa fakat Oracle'a teslim
onayı alınmadıysa GPU işini tekrar çalıştırmak gerekmez. Çalışan tarafında
**özel dizindeki bir önceki çalışmanın kaydını** incele ve tam dosya
özetini al:

```bash
sha256sum "$GPU_IS_DIZINI/result.json"
```

Bu değeri güvenilir ayrı bir yoldan Oracle operatörüne ilet. Önceki
iki komutta aynı iş dizinlerini, istek ve model özetlerini, TLS ve port
ayarlarını koru; yeni tek-iş kanal anahtarı kullan ve şu ekleri ver:

- Oracle: `offer ... --recover-result-sha256 "$ONAYLI_SONUC_SHA"`
- Çalışan: `pull ... --return-result-sha256 "$ONAYLI_SONUC_SHA"`

Kurtarma kipi isteği ağda tekrar açmaz, Ollama'ya bağlanmaz ve
başka bir sonuç veya model kabul etmez. Oracle'da sonuç yoksa tam dosya
bir kez yazılır. Sonuç zaten aynı baytlarla kaydedilmişse yalnız teslim
özeti geri verilir; farklı bir dosyanın üzerine yazılmaz. Çalışanda
sonuç yoksa bu yöntem işlemi yeniden başlatmaz.

### Alınan iş kaydedildi fakat yerel sonuç yoksa

Çalışan koptuğunda özel iş dizininde doğrulanabilir `request.json` var
ama `result.json` yoksa Oracle'dan işi tekrar çekme. Oracle'ın kalıcı
ayırma kaydı aynı isteğin yeniden açıklanmasını engeller. İlk yerel
çalışan hâlâ GPU kilidini tutuyorsa bekle; yerel sonuç oluşmuşsa onu
geri gönder. Sonuç oluşmadıysa ve operatör ilk iş için **yerel çıkarımı
tekrar çalıştırmayı açıkça onayladıysa**, ilk isteğin ve modelin özetlerini
ve **aynı** yerel GPU kilidi, bağlam, çıktı ve VRAM sınırlarını kullan:

```bash
python3 -B scripts/local_gpu_handoff.py run \
  --directory "$GPU_IS_DIZINI" --gpu-lease-dir "$AURA_GPU_LEASE_DIR" \
  --request-sha256 "$ISTEK_SHA" --model "$MODEL" --model-sha256 "$MODEL_SHA" \
  --context "$IS_BAGLAM" --max-tokens "$IS_TOKEN" \
  --min-vram-mib "$IS_VRAM_ALT" --max-vram-mib "$IS_VRAM_UST"
```

Bunlar ilk onaylı işten alınır; değişen sınırlarla yeniden çalıştırma.
İlk iş özel Ollama portu kullandıysa aynı `--port` değerini de ver.
Aynı iş ve model özetleriyle `inspect --diagnostics` çalıştırıldığında
`local_job_lock_held` yerel iş dizini kilidinin o anda tutulup
tutulmadığını gösterir. Kilit boş olsa bile bu anlık bilgi yeniden
deneme izni vermez. Sonuç varsa `finish_reason` değeri de raporlanır:
`length`, yanıtın çıktı sınırında kesildiğini, `stop` ise modelin
normal durduğunu bildirir. İstek ve yanıt metni gösterilmez.
İş dizini veya GPU hâlâ kilitliyse komut başlamaz. Bu adım ağdan yeni
istek çekmez ama önceki süreç sonuç yazamadan Ollama'ya ulaştıysa
**çıkarım yerelde ikinci kez çalışabilir**. Doğrulanmış yerel sonuç
yazılınca yukarıdaki yalnız-sonuç kurtarma akışını uygula. Yerel
`request.json` yoksa veya özeti uyuşmuyorsa bu yolla devam edilemez.

### Çalışan GPU kapasitesini önceden ayırma

Yeni bir iş çekmek için çalışan Linux hesabında **bir defa** yerel dosya
sisteminde, bu fiziksel GPU'ya ait ayrı bir 0700 dizin hazırla. Aynı GPU'ya
ait bütün `pull` komutlarına bu **aynı** yolu `--gpu-lease-dir` olarak
ver. Her iş için farklı kira dizini kullanma; bu bir sistem geneli GPU
kilidi değildir ve bu protokole katılmayan uygulamaları durdurmaz.
Desteklenen sürümü hem teklif hem çalışan ucunda birlikte güncelle.

Çalışan bu dizini başka bir iş kilitlediyse beklemez; uzaktaki teklife
bağlanmadan durur. Kimliği doğrulanmış, içeriği taşımayan ön kontrol,
istek ve model özetlerinin aynı olduğunu doğrular. Ardından yerel model
özeti ve Ollama'nın bildirdiği VRAM, tek seferlik isteği **çekmeden önce**
sınanır. `--min-vram-mib` en az 256; iş istasyonunun gereksinimine göre
daha yüksek verebilirsin. Model soğuksa istersen boş yüklemeye
`--warmup` ile açıkça izin ver. Yerel çalışan gerçek metni göndermeden
önce ve yanıtı teslim etmeden önce model/VRAM kontrollerini tekrar yapar.

Model yoksa, özet yanlışsa veya VRAM eşiği karşılanmadıysa teklif başka
bir uygun, yetkili çalışana kullanılabilir kalır. Ana süreç beklenmeden
kapanırsa bile çalışan işlem bitene kadar Linux kira kilidini bırakmaz;
kilit dosyası silmek gerekmez. Çalışan tamamlanıp sonuç yerelde kaydedilince
kira bırakılır; Oracle’dan HTTPS teslim onayı beklemek başka yerel GPU
işlerini engellemez.
Yalnız kayıtlı sonucu geri gönderme `--return-result-sha256` işlemi,
GPU'ya bağlanmadığı için bu kirayı gerektirmez. Bu yöntem fiziksel toplam
VRAM, tüm uygulamalar veya gerçek performans hakkında ölçüm değildir.

### Kesinti sonrası kayıtlı iş durumuna bakma

Ağ ve Ollama olmadan yerel iş dizinini incelemek için:

```bash
python3 -IB scripts/local_gpu_exchange.py inspect --directory "$GPU_JOB_DIR" \
  --request-sha256 "$REQUEST_SHA256" --model "$MODEL_TAG" --model-sha256 "$MODEL_SHA256"
```

Varsayılandan farklı kaynak bütçesi seçtiysen aynı dört sınırı ver.
Çalışan dizininde ayrı claim kaydı yoktur; orada komut bağlam ve token
sınırlarının çalışma anında uygulandığını yeniden kanıtlamaz.
Komut yalnız özetleri ve doğrulanmış kayıt varlığını gösterir; istemi, yanıtı
veya kanal anahtarını yazmaz. `claim_record_present=true` yalnızca teklifin
ayrıldığını gösterir, GPU çalışmış demek değildir. Çalışan tarafında
`result_file_present=true` ise yerelde tam sonuç var demektir, sunucunun
aldığı anlamına gelmez. Çalışan çıktısındaki `result_sha256` değerini mevcut
sonuç kurtarma komutlarının iki tarafına ver. Durum gözlemi yeni bir GPU işi
başlatmaz ve kesinti sırasında henüz yazılmamış sonuç için tahmin yürütmez.

### Tek onaylı iş için sınırlı GPU beklemesi

Yerel kirayı alan işin bitmesi yakındaysa yeni `pull` komutuna
`--gpu-wait-seconds 10` ekleyebilirsin. 0–30 saniye desteklenir; varsayılan
0, yani meşgul durumda hemen çıkıştır. Bekleme yalnız bu ön plandaki
çağrıda olur; bir iş kuyruğu, artalan görevi veya adil sıra garantisi değildir.
GPU meşgulse ve beklemeye izin verilmişse, uyumadan önce Oracle'a yalnız
kimliği doğrulanmış, içeriği taşımayan bir `HEAD` isteği gönderilir. Teklif
yoksa ya da onaylı kimlikler eşleşmezse bekleme başlamaz. Kira alınana kadar
teklif çekilmez, Ollama çalıştırılmaz ve iş dizini değiştirilmez.

Süre dolarsa yeni bir yerel iş oluşmaz ve uzak teklif alınmaz. Kira
boşalırsa teklif ve kimlikler yeniden doğrulanır; VRAM ile yerel model
ancak o zaman sınanır. Oracle teklif süresi bekleme sırasında uzatılmaz; teklif
bittiyse iş açılmaz. Bekleme sırasında ortak kira dizini değişirse komut
durur. Kayıtlı sonuç gönderimi GPU kullanmadığı için bu seçeneği almaz.

### Operatörün iki uçta sabitlediği kaynak bütçesi

Yeni bir iş için `offer` ve `pull` komutlarına **aynı dört değeri** ver:

```bash
--context 1024 --max-tokens 72 --min-vram-mib 1024 --max-vram-mib 1792
```

Bunlar örnektir, donanım önerisi değildir. Bağlam 256–8192, çıktı
1–1024 token ve bağlamdan küçük olmalıdır. Varsayılanlar 2048/256,
en az 256 MiB ve pratikte üst sınır yok (protokol üst tavanı 1 TiB).
İki uç da aynı sürümü kullanmalıdır. Bütçe veya kimlik uyuşmuyorsa
TLS ön denetimi teklifi çekmeden, modeli çağırmadan reddeder. Yerel
çalışan bu sayıları doğrudan Ollama'ya verir; Ollama yanıtında
token sayaçları varsa sınırları da denetler. Olağan teslim bildiriminde
onaylanan `resource_limits`, sonuç dosyasında iki VRAM örneğinin küçük
ve büyük olanı kaydedilir.

Sonlu VRAM tavanıyla önce modeli ayrı ve bilinçli olarak aynı
bağlam boyutuyla yükle; `--warmup` kullanılamaz. Yerel Ollama
[`/api/ps`](https://docs.ollama.com/api/ps) çalışmakta olan model için
`context_length` bildirmeli ve bu değer işin `--context` değeriyle
birebir eşleşmeli. Farklı bağlam isteği modeli yeniden yükleyebilir;
bu yüzden farklı veya bildirilmeyen bağlamda bir kez açılabilen teklif
çekilmez. İş bittiğinde bağlam yine doğrulanır. Çalışan yalnız
yüklenmiş modelin bildirdiği giriş/çıkış değerlerini denetleyebilir;
GPU sistem genelinde rezervasyon yapmaz ve çağrı ortasındaki anlık
tepeyi ölçmez. Tavana
sığmayan hazır model için uzak teklif tüketilmez. Eski çıktı üst örnek
içermiyorsa, sadece kesin dosya özetine bağlı kurtarma yapılabilir;
yeni bir sonlu üst sınırın karşılandığı iddia edilmez.

### Yeniden başlatmada aynı işin tekrar açılmasını önleme

Oracle tarafı, onaylı isteğin ilk baytını göndermeden önce iş
dizininde özel `claim.json` dosyasını oluşturur ve diske kaydeder.
Bu kayıt yalnız iş/model özetleri ve onaylı kaynak sınırlarını taşır;
istek metni, anahtar veya cihaz ayarı içermez. `HEAD` ön denetimi
kayıt oluşturmaz. Kayıt varsa aynı klasörden ikinci kez yeni bir
`offer` açılmaz; süreç öldürülse veya ağ yanıtı kaybolsa da bu
kural geçerlidir.

`claim.json`, isteğin kesin teslim edildiği veya GPU'nun onu çalıştırdığı
anlamına gelmez. Çalışanda kaydedilmiş sonuç varsa ayrı onaylı sonuç
özetiyle kurtarma yap; ilk onaylı iş/model/kaynak sınırlarını koru.
Sonuç da yoksa yeniden çalıştırma otomatik yapılmaz. Yokluğu doğrula,
sonra gerçekten yeniden çalıştırmak istiyorsan yeni özel bir iş dizini
ve yeni kanal anahtarıyla ayrı onay ver. Aynı dizindeki kayıtları silip
eski işi sıfırlamaya çalışma.

### İki hazır yerel GPU profili arasından seçim

İş için aynı sabit model ve sınırlarla çalışabilen iki hazır yerel Ollama
varsa, çekiş komutuna `--alternate-worker 11435 /ozel/ikinci-gpu-kirasi`
eklenebilir. İlk profil yine `--port` ve `--gpu-lease-dir` ile belirlenir.
Portlar farklı ve 127.0.0.1'de, kira dizinleri ayrı ve 0700 izinli
olmalıdır. Ayrı dizin, fiziksel GPU ayrılığının kanıtı değildir: her
Ollama sürecini doğru fiziksel GPU ile sınırlamak ve o GPU'yu kullanan
eğitim/çıkarım işlerinde aynı kira dizinini kullanmak operatöre aittir.
Bu seçenekle model önceden hazır olmalı; ısıtma, kira beklemesi ve kayıtlı
sonucu yeniden teslim kipleri birleştirilmez.

Worker önce sabitlenmiş TLS kanalını ve tek iş onayını doğrular. Birinci
profil meşgulse veya aynı model özeti, GPU belleği ve bağlam için kabul
kontrollerinden geçmezse ikinciyi sınar. İki profil de uygun değilse
isteği açmadan durur. Kabul edilen profil raporda `local_worker_profile`
alanında `primary` veya `alternate` olur. Bir kez istek açıldıktan sonra
iş hataya düşse bile diğer GPU'ya geçirilmez veya tekrarlanmaz. Bu özellik
yeni eğitim görevi açmaz, uzaktaki komut çalıştırmaz veya fiziksel GPU
kullanımını Ollama bildirimi dışında doğrulamaz.

### Birden çok açıkça onaylanmış işi bir defada çek

Yerel operatör, birbiriyle karışmayan 1–8 mevcut HTTPS teklifini sınırlı
bir çalışma halinde işleyebilir. Her teklif yine önceki ayrı onay ve
SHA-256 sabitleme adımıyla açılır. TLS kanalı, iş, anahtar ve kaynak bütçesi
tekli çalıştırmadakiyle aynıdır. Worker internette teklif aramaz veya
dinleyici açmaz; yerel tüneller önceden operatör tarafından kurulmuş olmalı.
Bir GPU için tek paylaşılan kira dizini kullanılır ve işler sırayla işlenir.

Worker tarafında 0700 kipli özel plan klasörü oluştur. İçine 0600 kipli
plan, 0600 kipli ayrı kanal anahtarları, güvenilen CA dosyaları ve her işin
kendi, boş 0700 kipli alt dizini konur. Plan dosya adları yalnızca doğrudan
alt öğe adlarıdır; tam yol, symlink, alt klasör yolu veya komut kabul edilmez.
Aşağıda tek satırlı bir planın biçimi var. Çok iş için jobs dizisine
farklı yerel kanal portu, istek özeti, anahtar ve dizinle yeni satır ekle.
Her satırdaki offer_host_port, belirtilen tünelin teklif tarafındaki portudur.

```json
{
  "version": 1,
  "model": "qwen3:4b-instruct-2507-q4_K_M",
  "model_sha256": "<onaylı model manifest özeti>",
  "budget": {"context": 2048, "max_tokens": 256, "min_vram_mib": 256, "max_vram_mib": 4096},
  "jobs": [
    {"directory": "is-a", "channel_key": "anahtar-a", "trust_ca": "ca-a.crt",
     "channel_port": 8444, "offer_host_port": 8443,
     "server_cert_sha256": "<sunucu sertifikasının DER SHA-256 özeti>",
     "request_sha256": "<Oracle tarafında doğrulanmış istek özeti>"}
  ]
}
```

### İncelenen metinlerden toplu işi hazırla

Yukarıdaki planı elle kurmak yerine 1–8 işin her satırında
`request_sha256` yerine `"message": "İncelenen Türkçe istek"` kullan.
Bu hazırlık girdisini 0700 kipli özel bir dizinde, 0600 kipli düz JSON
dosyası olarak kaydet. Yalnız bu işçiye göndermeye yetkili olduğun metinleri
gir. Yerel cihaz parolalarını ya da kanal anahtarlarını JSON'a koyma.

```bash
python3 -IB scripts/local_gpu_exchange.py prepare-batch \
  --spec "$INCELEDIGIM_OZEL_JSON" --spec-sha256 "$ONAYLI_GIRDI_SHA256" \
  --output "$OZEL_UST_DIZIN/yeni-paket"
```

Çıktı yeni olmalıdır; önceki bir paketi değiştirmez. Başarıda
`controller/<iş>/request.json` her isteği standart biçimde saklar.
`worker/<iş>` boştur. İki rol aynı `approved.json` belgesine ve çıktıda
bildirilen tek plan özetine sahiptir. İşçi kopyasında istek metni bulunmaz.
Komut yeni anahtar üretmez, herhangi bir veri göndermez ve GPU'yu
başlatmaz. İşlerin kimliklerini ve plan özetini yeniden incele; yalnız işçi
kopyasını yetkili makineye taşı, mevcut süreçle ayrı anahtarları ve güvenilen
CA dosyalarını kur, sonra denetleyicide onaylı teklifleri açıkça başlat.
Yarım kalan hazırlık dizinini yeniden kullanma; incele, ayrı özel ad seç.

### Koordinatörde tüm onaylı teklifleri tek komutla aç

Hazırlanan `controller/approved.json` dosyasını ve bağımsız, onaylı plan
özetini kullan. Aynı 127.0.0.1 IP SAN'lı TLS sertifikası paketteki açık
işlerin yaprak özetleriyle eşleşmeli. Her satırın ayrı koordinatör portu
(`offer_host_port`) ile belirttiği, 0600 kipli tek kullanımlık kanal
anahtarını `controller/` içine yerleştir. Tünel gerekiyorsa operatör iki
loopback ucunu önceden kurar. Komut yeni tünel ya da internet dinleyicisi
açmaz; işçinin yerel tünel portu (`channel_port`) farklı olabilir.

```bash
python3 -IB scripts/local_gpu_exchange.py offer-batch \
  --plan "$GPU_PAKETI/controller/approved.json" --plan-sha256 "$ONAYLI_PLAN_SHA256" \
  --cert "$SUNUCU_SERTIFIKASI" --tls-key "$SUNUCU_TLS_ANAHTARI" --offer-seconds 180
```

Ardından işçide mevcut `pull-batch` komutunu çalıştır. Koordinatör,
bütün ilgili girdileri doğrulayıp portları bağlamadan hazır bildirimi
vermez ve hiçbir istek işlemez. Her iş yine ayrı kimlik, onaylı kaynak
bütçesi ve kalıcı tek seferlik açıklama kaydı kullanır. Sonuç kabul edilen
port kapanır. Çıkış raporunda yalnız iş/sonuç özetleri ve `result`, `claimed`
veya `not_claimed` durumları bulunur; metin ve anahtar bulunmaz.
Tümü kaydedildiyse kod 0, bitmemiş iş varsa 3, plan/TLS gibi başlangıç
girdileri reddedilirse 2 döner.

Aynı planı yeniden açmak yalnız hiç alınmamış teklifleri açar. `claimed`
ancak sonucu olmayan bir satır için bu komut hiçbir zaman metni tekrar
vermez; mevcut sonuç varsa aşağıdaki özetle sabitlenmiş kurtarmayı kullan.
Bu koordinatör planında `batch-maintenance` ile değişiklik yapmak açık
oturumda yeni açıklamayı engeller; tekrar açmak için yeni bir `offer-batch`
komutu gerekir. Zaten açıklanmış bir işin aynı oturumda sonucunu teslim
etmesi engellenmez. Çoklu sonuç kanıtı gerçek HTTPS, test Ollama'sı ile
alınmıştır; fiziksel GPU veya Oracle dağıtımı kanıtı değildir.


Farklı işçi bölümleri farklı saatlerde hazırsa, planı değiştirmeden yalnız
hazır dalgayı aç. Yukarıdaki `offer-batch` ve işçideki `pull-batch`
komutlarının ikisine de aynı `--include-request "$ONAYLI_ISTEK_SHA256"`
seçeneğini ekle. Birden çok farklı istek için seçeneği tekrarla. Seçim,
programa yalnız SHA-256 olarak girilir, planın sırası ve güvenlik denetimleri
korunur. Seçilmeyen işler için koordinatör port açmaz; işçi istek göndermez.
Başarı kodu ve iş listesi bu dalgaya aittir, tüm plana değil. Daha sonraki
dalgada farklı bir seçim kullan; önceki dalgada alınmış iş aynı istekle
yeniden sunulmaz. Seçenek verilmezse önceki tüm plan davranışı korunur.

Her onaylı plan için ayrı bir **gözden geçirilmiş** SHA-256 değeri kullan.
Aşağıdaki ilk komut ağ veya GPU kullanmadan yalnız yerel üst veriyi gösterir.
İkincisi hazır işleri belirtilen süre ve adet sınırları içinde yürütür:

```bash
python3 -IB scripts/local_gpu_exchange.py inspect-batch \
  --plan "$GPU_PLAN" --plan-sha256 "$ONAYLI_PLAN_SHA256"
python3 -IB scripts/local_gpu_exchange.py pull-batch \
  --plan "$GPU_PLAN" --plan-sha256 "$ONAYLI_PLAN_SHA256" \
  --gpu-lease-dir "$AURA_GPU_KIRA" --batch-seconds 180 --timeout 45
```

GPU kirası doluysa `waiting_for_gpu`, iş dizini başka süreçte kilitliyse
`busy` görünür. Teklif veya model ön kontrolü hazır değilse
`preflight_not_ready` görünür. Bu çalıştırma o satırların içeriğini çekmez.
Operatör aynı onaylı planı şartlar düzeldiğinde yeniden çalıştırabilir;
iş kilitliyse önce diğer sürecin sonucunu ağsız incelemeyle kontrol et. Ön kontroller geçtikten sonra
ve istek için HTTPS GET gönderilmeden hemen önce özel dizine kalıcı giriş
kaydı yazılır. Bu kayıt varsa, bağlantı düşse veya süreç çökse bile aynı
satır yeniden çekilmez.

İlk yerel Ollama profili hazır değilse aynı onaylı işi yalnızca açıklama
öncesinde ikinci profile yönlendirebilirsin. Model etiketi ve özeti,
onaylı sonlu VRAM tavanı, bağlam, süre ve TLS kimliği iki profil için de
aynıdır. İkisi aynı fiziksel GPU üzerindeyse **aynı ortak kira dizinini**
göster; eşzamanlı işlem varsa o GPU'ya iki kere iş atanmaz:

```bash
python3 -IB scripts/local_gpu_exchange.py pull-batch \
  --plan "$GPU_PLAN" --plan-sha256 "$ONAYLI_PLAN_SHA256" \
  --gpu-lease-dir "$AURA_GPU_KIRA" --port 11434 \
  --alternate-worker 11435 "$AURA_GPU_KIRA"
```

Yalnız ikinci Ollama'nın gerçekten ayrı fiziksel GPU'ya bağlı olduğunu
ve kendi kira dizinini bütün çıkarım/eğitim süreçleriyle paylaştığını
doğruladıysan ikinci dizini ver ve `--confirm-independent-alternate-gpu`
ekle. Ayrı port tek başına ayrı GPU kanıtı değildir. Alternatif profil
kendiliğinden açılmaz veya modeli yüklemez. Bu komutta başarıyla teslim
edilen yeni satırlarda `local_worker_profile` hangi profilin kullanıldığını
gösterir; bu anlık bilgi sonraki ağsız durum çıktısına eklenmez.
Kalıcı açıklama kaydı yazıldıktan sonra alternatif profil çalışmaz;
kesintiye uğramış sonuç için mevcut kurtarma komutunu kullan.

Henüz açıklanmamış, kilitsiz bir işi kendi istek özetiyle yerelde iptal et:

```bash
python3 -IB scripts/local_gpu_exchange.py inspect-batch \
  --plan "$GPU_PLAN" --plan-sha256 "$ONAYLI_PLAN_SHA256" \
  --cancel-request-sha256 "$IPTAL_EDILECEK_ISTEK_SHA256"
```

Bu seçenek ağ, kanal anahtarı veya GPU kullanmaz. İptal kaydı yeniden
başlatmada korunur ve `cancelled` satır çalıştırılmaz. Başlamış veya kilitli
iş iptal edilmez; başka bir makinede açık teklifi bu komut kapatmaz.
Yerel iş dizininden tekli `pull` ile de bu iptal aşılamaz.

Kalıcı durumlar `ready`, `cancelled`, `attempted_no_result`,
`local_result_not_confirmed` ve `delivered` olarak gösterilir. İstek ve
yanıt metni, anahtarlar ve özel yollar yazdırılmaz. `pull-batch` tüm
satırlar teslim edilmiş veya yerelde iptal edilmişse 0, bitmemiş satır
varsa 3, plan veya güvenlik kontrolü reddedildiyse 2 ile çıkar.

### Toplu işte yalnız mevcut sonucu yeniden teslim et

`local_result_not_confirmed` durumunda `inspect-batch` çıktısındaki
iş ve sonuç özetlerini operatör kaydıyla doğrula. Oracle tarafında aynı
iş dizini, iş ve model özetleri, bütçe, sertifika ve portla
`offer ... --recover-result-sha256 "$ONAYLI_SONUC_SHA"` aç.
İki uçta bu iş için **yeni**, ayrı 0600 kipli kanal anahtarı kullan.
Çalışanda anahtar dosyası planın yanında olmalı; planı veya eski
anahtar dosyasını değiştirme.

```bash
python3 -IB scripts/local_gpu_exchange.py recover-batch-result \
  --plan "$GPU_PLAN" --plan-sha256 "$ONAYLI_PLAN_SHA256" \
  --request-sha256 "$ONAYLI_ISTEK_SHA" --result-sha256 "$ONAYLI_SONUC_SHA" \
  --recovery-key-name sonuc-anahtari
```

Bu komut seçilen tek işte yalnız var olan ve özeti eşleşen sonucu
gönderir. Karşı uç aynı özeti onaylayınca toplu iş fişi yazar.
Başlamamış, iptal edilmiş veya yerel sonucu olmayan iş açılamaz.
İstek tekrar çekilmez, Ollama çalıştırılmaz ve GPU kirası alınmaz.
Fiş yazıldıktan sonra aynı işlem ağ veya anahtar kullanmadan
`delivered` döndürür; fişi elle oluşturma.

### Koordinatörde onaylı yanıtları tüketme

Bir veya daha fazla GPU işi sonuç verdiğinde, koordinatördeki özel dizinde
yalnızca doğruladığın sonuçları aşağıdaki komutla tür bilgili JSON raporuna
al. Sonuç özetini koordinatörün başarılı TLS alım makbuzundan, istek
özetini de açıkça onayladığın plandan al. Birden çok yanıt için
`--include-result` seçeneğini yinele. Seçim vermezsen sadece durum raporu
oluşur; daha önce gelen ama seçilmeyen sonuçların metni okunmaz.

```bash
python3 -IB scripts/local_gpu_exchange.py collect-batch \
  --plan "$COORDINATOR/approved.json" --plan-sha256 "$PLAN_SHA" \
  --include-result "$REQUEST_SHA:$RESULT_SHA" \
  --output "$COORDINATOR/reviewed-results.json"
```

Rapor plan sırasını korur; `busy`, `not_claimed`, `awaiting_result` ve
`result_not_selected` satırlarında yanıt yoktur. `collected` satırlarında
istek ve sonuç özetleriyle yanıt bulunur. `finish_reason: length` kesilmiş
yanıt demektir. Özeti uyuşmayan bir dosya için rapor yazılmaz. Dosya özel
(0600) ve tek seferliktir; komut satırında yalnız rapor özeti ve durum
sayıları görünür. İş başlatmaz, ağa bağlanmaz ve yanıtı eylem olarak
çalıştırmaz. Model metnini sadece veri olarak değerlendir.

Bir paket ancak seçtiğin bütün sonuçlar hazır olduğunda teslim edilecekse
aynı komuta `--require-all-selected` ekle. En az bir istek/sonuç özeti çifti
gerekir. Bu mod, seçilmeyen işleri açmadan yalnız onaylanan satırları plan
sırasında tek özel dosyada yayımlar. Seçili sonuç eksik, kilitli, kesilmiş
veya özeti farklıysa hiçbir teslim dosyası oluşturmaz. Durumu ayrı raporda
inceleyip aynı sonuçları yerelde yeniden toplayabilirsin; GPU işi veya ağ
isteği yeniden başlatılmaz. Var olan raporun üzerine yazılmaz.

### Onaylı sonuçlardan yeni bir özet veya karşılaştırma işi hazırlama

İlk sonuçları yerelde incele ve yalnızca yeni işte bulunmasına izin verdiğin
metinleri seç. Komut her kaynak için onaylı planı, ilk isteği, koordinatör
makbuzunu ve sonuç özetini yeniden doğrular. Bir özet 1–3, bir karşılaştırma
2–3 sonuç alır. Yarım bitmiş ve mevcut iş boyut sınırını aşan metinler kesilip
gönderilmez; hazırlık reddedilir. Seçim sırası yeni istekte korunur.

```bash
python3 -IB scripts/local_gpu_exchange.py prepare-follow-up \
  --plan "$COORDINATOR/approved.json" --plan-sha256 "$PLAN_SHA" \
  --include-result "$FIRST_REQUEST_SHA:$FIRST_RESULT_SHA" \
  --include-result "$SECOND_REQUEST_SHA:$SECOND_RESULT_SHA" \
  --operation compare-tr --output "$COORDINATOR/comparison"
```

Bu komut Ollama çağırmaz, ağa bağlanmaz ve anahtar üretmez. Yeni 0700
dizininde 0600 kipli `request.json` ile seçenekleri ve kaynak özetlerini
birbirine bağlayan `follow-up.json` oluşturur. Komut çıktısında yalnızca
yeni dosya özetleri ve kaynak sayısı bulunur; kaynak metin basılmaz.
Çalıştırmak istersen yeni isteğin metnini incele, verilen **yeni istek
özetini** onayla ve mevcut tek iş `offer` / `pull` akışını yeni bir kanal
anahtarı ve kendi iş bütçesiyle kullan. Sonuç metni güvenilmez veridir;
hiçbir model yanıtı araç çağrısı, komut veya onay olarak işlenmez.

### Hazırlanmış toplu işi ayrı işçilere böl

`partition-batch`, başlamamış bir paketin boş `worker` ağacındaki onaylı
planı, her işin tam bir işçiye gittiği ayrı v1 alt planlara böler. İşçi başına
beyan edilen VRAM kapasitesi ve görev sayısı üst sınırı kontrol edilir.
Kaynak plan sonlu bir `max_vram_mib` taşımalıdır ve bu sınır her işçiye
sığmalıdır. Kapasite beyanı bir ölçüm değildir; çekme sırasında mevcut
işçi kabulü, GPU kirası ve VRAM sınırları yine uygulanır.

Özel, 0600 atama JSON'u şu biçimdedir (yer tutucular tam SHA-256 ile değiştirilir):

```json
{
  "version": 1,
  "plan_sha256": "<kaynak-plan-sha256>",
  "workers": [
    {"name":"birinci","capacity_vram_mib":6144,"max_jobs":2,"requests":["<istek-1-sha256>"]},
    {"name":"ikinci","capacity_vram_mib":8192,"max_jobs":1,"requests":["<istek-2-sha256>"]}
  ]
}
```

```sh
python3 -IB scripts/local_gpu_exchange.py partition-batch \
  --plan /ozel/paket/worker/approved.json --plan-sha256 "$PLAN_SHA" \
  --assignment /ozel/atama.json --assignment-sha256 "$ATAMA_SHA" \
  --output /ozel/isci-planlari
```

Her işçi için ayrı `approved.json`, 0700 boş iş dizinleri ve özel
`partition.json` özeti çıkar. Kanal anahtarları, iş içeriği, sonuçlar ve
sertifikalar kopyalanmaz; ağ ya da Ollama çağrısı yapılmaz. Bölmeden sonra
eski işçi planını kullanma: araç başka bir makinedeki kopyayı iptal etmez.
Koordinatörde özgün istekler ve tek kullanımlık teklifler korunur.
İşçiye yalnız kendi alt planını ve ilgili ayrı kanal malzemesini ver;
`pull-batch --plan-sha256` için o alt planın özetini kullan. Başladıktan sonra
işi yeniden dağıtmak için bu araç kullanılmaz; mevcut kurtarma akışı geçerlidir.

### Bölümlerin sonucunu yerelde uzlaştır

`reconcile-partition`, koordinatörün özgün `approved.json` planı ve ayrı
işçilerin yerel kanıt dizinleriyle, çalışma girdisi ve sonuç metni
göstermeden bir durum özeti çıkarır. Bir işçinin dizini bu makinede
yoksa bu, o işçinin çalışmadığı anlamına gelmez.

```sh
python3 -IB scripts/local_gpu_exchange.py reconcile-partition \
  --controller-plan /ozel/paket/controller/approved.json --plan-sha256 "$PLAN_SHA" \
  --partition /ozel/isci-planlari/partition.json --partition-sha256 "$BOLUM_SHA"
```

Her görevde koordinatör ve işçi durumlarını, varsa iki SHA-256 sonuç
özetini ve operatörün inceleyeceği sonraki adımı gösterir. `matching_result`
iki sonucu karşılaştırır; `controller_result` yalnız koordinatörde görülen
sonucu belirtir. `worker_result_only` için kurtarma ancak ayrı onayla ve
mevcut sonuç-kurtarma akışıyla yapılır. `conflict`, `delivery_uncertain`
ve `busy` yeniden gönderme izni değildir. Komut dosya değiştirmez,
anahtar okumaz, ağ bağlantısı kurmaz veya görev başlatmaz. Rapor yalnız
verilen yerel kanıtları gözlemler; uzaktaki makinenin canlı durumunu
belgelemez ve bütün işler için tek bir atomik anlık görüntü değildir.

### Ayrı işçilerin onaylanmış sonuçlarından takip işi

`reconcile-partition` çıktısıyla seçilen 2–3 farklı işçinin istek/sonuç
SHA-256 çiftlerini incele. Aynı işçiden birden fazla sonuç, yerel teslim
fişi eksikliği, iki tarafın özeti arasındaki fark veya kesilmiş yanıt bu
işlemde kabul edilmez. Komut gerçek plan ve bölümleri tekrar okur;
durum raporunu yürütme yetkisi olarak kullanmaz.

```bash
python3 -IB scripts/local_gpu_exchange.py prepare-partition-follow-up \
  --controller-plan /ozel/koordinator/approved.json --plan-sha256 "$PLAN_SHA" \
  --partition /ozel/isci-bolumleri/partition.json --partition-sha256 "$PARTITION_SHA" \
  --include-result "$ISTEK_1_SHA:$SONUC_1_SHA" \
  --include-result "$ISTEK_2_SHA:$SONUC_2_SHA" \
  --operation compare-tr --output /ozel/koordinator/bolum-karsilastirmasi
```

`summarize-tr` de kullanılabilir. Çıktıda yalnız özel `request.json` ve
işçi, işçi planı ve teslim özetlerini bağlayan `follow-up.json` vardır.
Hazırlık sırasında ağ, model veya ek işlem çalışmaz; cevaplar güvenilmeyen
metin olarak kalır. İsteği gönderme kararı ayrı bir yeni kanal anahtarı
ve açık teklif/çekme onayı gerektirir. Bunlar yerel dosya kanıtlarıdır,
fiziksel GPU kimlik doğrulaması değildir.

### İş almadan yerel işçi hazırlığını denetle

```bash
python3 -IB scripts/local_gpu_exchange.py preflight-batch-worker \
  --plan /ozel/isci/approved.json --plan-sha256 "$PLAN_SHA" \
  --gpu-lease-dir /ozel/ortak-gpu-kirasi --port 11434 --timeout 4
```

Bu komut onaylı planın modelini ve kaynak sınırlarını yerel Ollama'nın
`/api/tags` ve `/api/ps` gözlemleriyle karşılaştırır. İş, anahtar veya TLS teklifini
okumaz; model yüklemez, istem göndermez, iş almaz. Ortak GPU kira kilidi
tutulmuşsa Ollama'ya da erişmez. Çıkış kodu 0 yalnız `ready_snapshot`, 3 meşgul
veya model/VRAM/bağlam koşulu sağlanmamış, 2 geçersiz plan ya da komut girdisi
anlamına gelir. Gözlenen VRAM Ollama'nın o an bildirdiği bayt sayısıdır;
fiziksel GPU kimlik kanıtı, rezervasyon veya daha sonra çekme yetkisi değildir.
İşin ayrı onaylı TLS çekişi bütün mevcut kontrolleri yeniden uygular.

### Bir GPU iş grubunu bakım için duraklat ve yeniden aç

```bash
python3 -IB scripts/local_gpu_exchange.py batch-maintenance \
  --plan /ozel/isci/approved.json --plan-sha256 "$PLAN_SHA" --mode pause
```

Aynı komutun `status` ve `resume` kipleri vardır. Durum, özel plan
dizininde ilgili plan özetiyle birlikte kalır. Duraklatma yeni iş
rezervasyonunu durdurur. Daha önce yerelde ayrılmış iş normal şekilde
tamamlanıp sonucu gönderebilir; yarıda kesilmez. Ayrı sonuç kurtarma da
girdiyi yeniden açıklamadığı için etkilenmez. Bu durum yalnızca ilgili
yerel plan dizinini kapsar, başka kopyaları veya uzak işçileri durdurmaz.

`resume` yalnız yeni çekişe izin verir; iş başlatmaz. Bakım sırasında
çalışan eski `pull-batch` süreci, bu arada `resume` verilmiş olsa bile sonraki
işe geçmez. Hazır olduğunda yeni ve açık `pull-batch` komutunu ver. Mevcut
TLS ve GPU kabul kontrolleri değişmez.

### Başlamamış bir işçi bölümünü başka özel dizine taşı

Yeni yerel işçi için aynı dosya sisteminde ayrı bir `0700` bölüm dizini
hazırla ve ona yalnızca değiştirilmemiş, aynı özeti taşıyan `partition.json`
dosyasını `0600` olarak yerleştir. Kaynak işçi planını önce
`batch-maintenance --mode pause` ile duraklat.

```bash
python3 -IB scripts/local_gpu_exchange.py relocate-untouched-shard \
  --controller-plan /ozel/koordinator/approved.json --plan-sha256 "$PLAN_SHA" \
  --partition /ozel/onceki-bolum/partition.json --partition-sha256 "$BOLUM_SHA" \
  --worker worker-0 --destination /ozel/yeni-bolum --replacement-capacity-vram-mib 8192
```

Komut işçi dizinini aynı dosya sistemi içinde **üzerine yazmadan atomik olarak
taşır**, kopyalamaz. Koordinatör teklifi açıkken, iş ayrılmış veya sonuçlanmışsa,
işçi dosyaları boş değilse ve bölümde anahtar, TLS güven dosyası ya da başka
veri varsa durur. Koordinatör istemi okunmaz, hiçbir ağ isteği yapılmaz.
İşçi etiketi, plan özeti, onaylı model ve TLS sınırları değişmez. Yeni kapasite
operatör beyanıdır; donanım ölçümü veya ağ yetkisi değildir. Bu işlem uzak
kopyaları iptal etmez ve dosya sistemleri arası taşıma yapmaz.

Yeni dizinde güven dosyalarını ve tek kullanımlık anahtarları ayrı onayla
hazırla. Plan taşındığında hâlâ duraklatılmıştır; yeniden açmak ve çekmek
için iki ayrı açık komut gerekir. Eski yol artık işi alamaz. Birden fazla
bölüm ağacı varsa uzlaştırma yalnız belirttiğin ağaçta görünen kayıtları
gösterir.

### Bölüm işçilerini gözlemle ve karşılaştır

Her işçi, kendi **onaylı** bölüm planı ve ayrılmış GPU kira diziniyle
`preflight-batch-worker --timestamp` çalıştırabilir. JSON çıktısını
özel, 0700 bir dizinde, işçi adıyla eşleşecek biçimde
`<işçi>.readiness.json` (0600) olarak sakla. Hazır olmayan sonuç da bir
gözlemdir (çıkış 3); gözlemin SHA-256 değerini bağımsız olarak doğrula.

Koordinatörde onaylı ana planı ve bölümü belirterek
`inventory-partition --controller-plan ... --plan-sha256 ... --partition ... --partition-sha256 ... --observations ... --observation worker-0:SHA`
çalıştır. Her ek işçi için ayrı `--observation` ver. Varsayılan geçerlilik
120 saniyedir (en çok 600); makinelerin saati eşzamanlı olmalıdır. Eksik/eski
gözlem işçiyi önermez. Tek rapor, sabit model ve sınırlarla eşleşen Ollama
VRAM/bağlam anlık ölçümlerini gösterir. SHA yalnız içerik bütünlüğüdür;
kimlik tasdiki, gerçek kart kapasitesi veya iş kabulü değildir.
Koordinatör ağ açmaz ve iş başlatmaz; normal kabul ve güncel kaynak
denetimleri değişmez.

### Hazır işçilerden bir yerleşim taslağı oluştur

`plan-inventoried-placement` için aynı envanter seçeneklerini ve ayrıca
`--worker-plan <boş kaynak işçi planı>`, en az iki ayrı
`--worker-slots <işçi>:<azami iş adedi>`, `--output <yeni özel dosya>`
ver. Yalnız taze ve eşleşen gözlemleri kullanır; iş sayısını operatör
sınırlar, Ollama VRAM örneğinden kapasite çıkarılmaz. Açıklanmış iş,
kilitli dizin, dolu kaynak veya önceki işçi dizini işlemi durdurur.
Tüm işler, eş bütçeli işçiler arasında sırayla dengelenir. Komut bir
yerleşim dosyası yazar, iş başlatmaz veya taşımayı uygulamaz.

Dosyayı incele, özetini bağımsız olarak doğrula ve istersen mevcut
`partition-batch` ile yeni özel dizinde hazırla. Bu aşama önceki
kopyaları iptal etmez. Gözlemin tazeliği taslak anına aittir; ayrı onay,
önceki kopyaları devreden çıkarma, normal kaynak kabulü ve tek seferlik
açıklama kuralları değişmez.


### Bakımda boş teklif kanallarını kapat

Koordinatör planında `batch-maintenance --mode pause` yeni açıklamayı
hemen engeller; `offer-batch` boş teklif portlarını da sonraki bakım
kontrolünde kapatır. Daha önce ayrılmış iş, mevcut TLS kanalında ve
ilk teklif süresi içinde sonucunu döndürebilir. `resume` eski işlemi
yeniden açmaz; yeni bir açık `offer-batch` çağrısı gerekir. Kapanış
raporunda `local_https_batch_drained` ve her işin son durumu görünür;
sonucu gelmeyen ayrılmış işler yeniden çalıştırılmaz.

Duraklatılmış **koordinatör** planında
`batch-maintenance --mode status --check-coordinator-drain` çalıştır.
Bütün iş dizinlerini aynı anda paylaşımlı kilitle gözler; tutarsız,
erişilemeyen veya hâlâ kullanımda olan dizinde çıkış kodu 3 döner.
Kanallar kapalı olsa da daha önce ayrılmış sonuç eksikse
`result_recovery_required` görünür. İşi yeniden açıklama; yalnız mevcut
sonucun sabit özetiyle normal kurtarma akışını kullan. Bu komut ağ
bağlantısı açmaz, dosya yazmaz, istem veya yanıt metni göstermez.
Yalnız bu yerel, sabitlenmiş planın anlık durumunu doğrular.

Birden fazla işçinin durumunu incelemek için mevcut SHA sabitli
`reconcile-partition` komutuna `--review-queue` eklenebilir. Rapor önce
çelişkileri, sonra yalnız sonuç kurtarma adaylarını, ardından yeniden
kontrol edilecek kanıtları ve diğer incelemeleri gruplar; bitmiş iptaller
gruplara girmez ancak sayılır. Rapor yalnız yerel anlık kanıttır, bir işlem
onayı değildir; hiçbir işi başlatmaz, yeniden oynatmaz veya kurtarmaz.
Uygulamadan önce mevcut denetim ve bağımsız onay adımları geçerlidir.

Birden çok işçide tamamlanan sonuçları tek seferde kontrol etmek için
`reconcile-partition --completed-results` kullan. Yalnız her işin iki tarafta
da doğrulanan sonuç özeti eşleşirse tek bir özet döner. Meşgul, eksik veya
eşleşmeyen bir iş varsa kısmi özet dönmez. Çıktıda yalnız işçi adı ve SHA-256
özetleri bulunur; yanıt metni, anahtar ve yerel dosya yolu yoktur. Bu özet
imza, çalıştırma veya sonuç kurtarma yetkisi vermez.

Tamamlanma özetinden yeni takip işi hazırlamak için
`prepare-partition-follow-up` komutunda incelenen `--completion-receipt-sha256`
ve ayrı işçilerden 2–3 açık `--include-request REQUEST_SHA` seçimi kullan.
Araç tamamlanma özetini yeniden doğrular ve seçili sonuçların SHA değerlerini
ondan alıp yazmadan önce iki tarafta tekrar kontrol eder. Yeni taslak eski
istekleri yeniden çalıştırmaz; gönderim ayrıca onaylanır.

### Birden çok işçiden seçili yanıtları teslim alma

Yeni bir model çağrısı yapmadan, tamamlanan ve işçisi tarafından alındığı
onaylanan belirli yanıtları tek bir özel JSON dosyasına al:

```bash
python3 -IB scripts/local_gpu_exchange.py collect-partition-results \
  --controller-plan "$CONTROLLER_PLAN" --plan-sha256 "$PLAN_SHA" \
  --partition "$PARTITION_INDEX" --partition-sha256 "$PARTITION_SHA" \
  --include-result "$REQUEST_A_SHA:$RESULT_A_SHA" \
  --include-result "$REQUEST_B_SHA:$RESULT_B_SHA" \
  --output "$(dirname "$CONTROLLER_PLAN")/selected-results.json"
```

Her seçimin sonuç özeti hem koordinatörde hem ilgili işçinin teslim
makbuzunda eşleşmeli. Diğer isteklerin tamamlanmasını beklemek gerekmez;
seçili sonuçlardan biri eksik, kilitli, değiştirilmiş, onaysız veya kesilmişse
hiçbir rapor yazılmaz. Dosya özel plan dizininde yeni bir adla, 0600 kipinde
oluşur; varsa üzerine yazılmaz. Terminale yanıt metni değil rapor özeti ve
SHA-256 değeri çıkar. Komut iş başlatmaz, yeniden oynatmaz ve yanıtı ağa
göndermez. JSON yanıt içeriği komut veya yetki değildir.

### Bölümlenmiş planın sonraki dalgasını incele

`reconcile-partition` için kullandığın iki sabit SHA-256 ve yerel plan
yollarına `--wave-review --wave-limit 4 --wave-per-worker 1` ekle.
Bu salt okunur öneri, koordinatörün `controller_requests` özetlerini
ve her işçinin ayrı `plan_sha256` değeriyle seçili `requests` listesini
gösterir. Çıktıda boş seçim varsa iş açma. Aksi halde operatör,
özetleri ayrı inceleyip seçer; koordinatörde ve her işçide mevcut
`--include-request` seçeneğiyle uygular. Bir işçide yerel kanıt eksik,
çelişkili veya meşgulse o işçi bekler; sağlıklı diğer işçiler önerilebilir.
Tamamlanan, iptal edilen veya daha önce açıklanmış iş yeniden önerilmez.
Rapor anlık yerel kanıttır; fiziksel kapasite, takvim rezervasyonu veya
yetki vermez. Karardan önce yeniden kontrol et. Mevcut bakım, izin,
TLS, GPU kiralama ve tek seferlik açıklama denetimleri değişmez.
