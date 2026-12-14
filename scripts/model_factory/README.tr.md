# AURA Model Factory: yerel üretim adayı

Bu klasör kaynak kodu içerir. Ubuntu görüntüsü, veri kümesi, Qwen ağırlıkları,
derlenmiş araç, parola veya hazır model içermez. Canlı Windows ve GTX 1660 Ti
CUDA kabulü yapılmadan iş tamamlanmış sayılmaz.

1. Windows’ta `Install-AuraModelFactory.ps1` ile önce salt okunur ön kontrolü
   al. Ayrı ve doğrulanmış Ubuntu 24.04 x64 WSL kök arşivi ve SHA-256 gerekir.
   Ayrıntı: [WSL kurulum notu](../../docs/22_IMPLEMENTATION/AURA_MODEL_FACTORY_WSL.md).
   Betik yalnız açık `-Apply` ile `D:\aura-model-factory\wsl` altında yeni
   dağıtım oluşturur. C:’ye taşımaz, SSD temizlemez veya mevcut dağıtımı kapatmaz.
2. Yalnız yeni `AURA-Model-Factory` dağıtımında yetkisiz bir Linux kullanıcısı
   ve kendisine ait 0700 izinli `/opt/aura-model-factory` oluştur. Ubuntu
   Python 3.12, Git, CMake, C++ araçları ve uv 0.13.13 hazır olmalı.
   Windows’un NVIDIA sürücüsü WSL tarafından görülebilmeli; WSL içine Windows
   sürücüsünü ayrıca kurma. Host ayarları gerekliyse ayrı onayla ele al.
3. Ardından aynı WSL kullanıcı terminalinde, kaynağın kökünden:

```bash
MF=/opt/aura-model-factory
AURA_MF_ROOT="$MF"
ACT=scripts/model_factory/model-factory.sh
bash "$ACT" init
bash "$ACT" snapshot
```

`init` bağımlılıkları ayrı ext4 sanal ortamına kilit ve hash kontrolüyle kurar.
İndirme veya ilk bağımlılık yükleme yarım kalırsa aynı `init` komutunu
yeniden çalıştır. Yalnız bu aracın aynı kilit özetiyle oluşturduğu özel
sanal ortam devam ettirilir; tamamlanmış ortam yeniden kurulmaz. Önceki
sürümlerin işaretsiz veya başka derlemenin ortamı yerinde kalır; araç
dosyaları sahiplenmez veya silmez. Böyle bir ortam varsa inceleyip ayrı
bir dizine taşıdıktan sonra yeni kurulum başlat.
`snapshot` yalnız [Qwen3-4B-Instruct-2507’nin sabit sürümünü](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507/tree/cdbee75f17c01a7cc42f958dc650907174af0554)
indirir. Ağ kesilirse veya süreç kapanırsa aynı `snapshot` komutunu yeniden
çalıştır; özel, commit’e bağlı indirme alanındaki sağlam parçalar ve Hugging
Face kontrol noktası verisi korunur. İkinci eşzamanlı çağrı beklemeden
reddedilir; yeni sürümde süreç kapanınca kilit kendiliğinden kalkar. Önceki
indiriciden kalan bir `.lock` görülürse, eski işlem çalışmadığını doğruladıktan
sonra kilidi elle ayrı bir konuma taşı; yeni komut eski kilide dokunmaz.

Üç ağırlık parçası ve tokenizer, sabit sürümün yayımlanmış SHA-256 değerleriyle
eşleşmeden model hazır dizinine alınmaz. Yarım dosya veya farklı bir model
yerine geçmez; tamamlanmış dizinin üzerine yazılmaz. Son dizinde indirme
önbelleği yoktur. Model, geçici veri, önbellek ve checkpoint’ler D:’deki VHDX
içinde kalır. Üretim ortamı/driver kurulumu ve indirme bu teslim hazırlanırken
kullanıcının bilgisayarında çalıştırılmadı.

## Kısa GPU kabulü ve devam

İncelenip onaylanmış Parquet’i ayrı kaydedilen SHA-256 ve veri setinin
gerçek lisans listesiyle kullan. Paylaşılan girdi yolu
`/mnt/d/aura-model-factory/input` olabilir. Önce küçük, ayrı bir kabul
çalışması başlat; örnek 256 token ve iki adımdır, VRAM garantisi değildir.

```bash
bash "$ACT" train \
  --dataset /mnt/d/aura-model-factory/input/reviewed.parquet \
  --dataset-sha256 "$ONAYLI_PARQUET_SHA256" --allow-license CC0-1.0 \
  --run-dir "$MF/runs/kabul01" --max-length 256 --steps 2 --save-steps 1 --accumulate 2
```

Aynı ayarlarla kesilen çalışmayı devam ettirmek için son tamamlanmış
checkpoint’in adımını `--resume-step N` olarak ekle. Son eğitim adımı
tamamlandı ama adapter henüz yayımlanmadıysa aynı son adımla devam etmek
adapter’i yeniden dışa aktarır; ek optimizer adımı çalıştırmaz. FP16
koşusunda scaler durumu da checkpoint’in parçasıdır. Çalışan süreç ölürse
Linux çalışma kilidini bırakır; `.training.lock` dosyasını elle silme.
Daha yeni fakat yarım kalmış bir checkpoint varsa araç eski adımı seçip
üzerine yazmaz; yarım dizini inceleyip eğitim alanının dışında korumaya
aldıktan sonra son tamamlanan adımı seç. Yalnız bu uygulamanın aynı özel
çalışmada ürettiği yerel checkpoint kullanılmalı. Harici checkpoint yükleme. Başarılı GPU kanıtı: iki gerçek optimizer adımı, safetensors adapter,
ve çıkıp yeniden aynı koşu altında resume testi. Bağlam sınırını aşan veri
sessizce kesilmez; onaylı kısa kabul alt kümesi hazırla. GPU sonucu gelmeden
daha büyük bağlam veya eğitim süresi için garanti verilmez.

## Üretim ve gerçek model kıyası

`bash "$ACT" gguf --help` ile sabit llama.cpp derlemesi, BF16 birleştirme,
Importance Matrix, Q4_K_M/Q5_K_M, Ollama Modelfile ve SHA-256 aktarım
paketi komutlarına eriş. [GGUF komutları](../../docs/22_IMPLEMENTATION/AURA_MODEL_FACTORY_GGUF.tr.md).
Kaynağı elle tag seçmeden hazırlamak için `bash "$ACT" gguf fetch-source --output "$LLAMA_KAYNAK"`
çalıştır. Bu adım yalnız sabit herkese açık Git commit’ini indirir; derleme ayrı komuttur.
Sonra iki kurulmuş yerel model ve ayrı onaylı Türkçe test kümesiyle
`bash "$ACT" evaluate --help` üzerinden gerçek model kıyasını çalıştır.
Ne paket oluşturmak ne de aktarım özetini doğrulamak kendi başına model
kalitesi ya da Oracle kurulum kabulü değildir.

### Yerel GGUF sürüm seçimi ve geri alma

Aşağıdaki komutlar yalnız yerel **sürüm seçimini** değiştirir. Model Factory'nin
hazır GGUF aktarım dizinlerini kullanır, dosyaları kopyalamaz veya Ollama servisine
istek göndermez. Her aktarım dizini bu Linux hesabına ait ve 0700 kipli olmalıdır.
İki sürümün dizinini de sakla; taşınmış/değiştirilmiş sürüm seçilemez. Beklenen
SHA-256 değerini üretim kaydından al; teslim edilen dosyadan yeni güven kökü türetme.

```bash
./model-factory.sh release init
./model-factory.sh release register --directory "$ILK_AKTARIM" --manifest-sha256 "$ILK_SHA"
./model-factory.sh release select --manifest-sha256 "$ILK_SHA" --quantization Q4_K_M --expect-active none
./model-factory.sh release register --directory "$YENI_AKTARIM" --manifest-sha256 "$YENI_SHA"
./model-factory.sh release candidate --manifest-sha256 "$YENI_SHA" --quantization Q5_K_M
# Önce aday etiketini ayrı kur ve değerlendir; ancak kabul edersen seç:
./model-factory.sh release select --manifest-sha256 "$YENI_SHA" --quantization Q5_K_M --expect-active "${ILK_SHA}:Q4_K_M"
./model-factory.sh release show
./model-factory.sh release rollback --expect-active "${YENI_SHA}:Q5_K_M"
```

`show` aktif sürümün doğrulanmış Modelfile yolunu, GGUF özetini ve ayrı Ollama
etiketini döndürür. `candidate`, aynı doğrulamayı seçimi değiştirmeden yapar.
Seçilen GGUF'un yapısı ve SHA-256 değeri aynı güvenli okumada kontrol edilir.
Diğer quantization dosyası ve aktarım dosyalarının özetleri de doğrulanır;
ikinci bir büyük dosya okumasını kaldırmak bütünlük kontrolünü kaldırmaz.
Bunlar yalnız dosya seçimi yapar; Ollama kurulumu veya modelin çalıştığına
dair kabul değildir.

### Yalıtılmış Ollama’ya aktarım, seçim ve geri alma

Her aday için yeni özel bir Ollama deposu oluştur. Mevcut Ollama hizmeti,
ayarları, modelleri ve etiketleri değişmez. Elle yüklediğin güvenilir Ollama
dağıtımının **yürütücü dosya** SHA-256 değerini bağımsız kaynaktan al; bu,
sıkıştırılmış dağıtım arşivinin özeti değildir. Yürütücünün normal dağıtımı
ve beraberindeki yerel kütüphaneler güvenilir olmalıdır.

```bash
mkdir -m 700 "$OZEL_ADAY_DEPOLARI"
ortak=(--store-root "$OZEL_ADAY_DEPOLARI")
aday=(--manifest-sha256 "$YENI_SHA" --quantization Q5_K_M)
./model-factory.sh release stage-ollama "${ortak[@]}" "${aday[@]}" \
  --ollama-binary "$GUVENILIR_OLLAMA" --ollama-sha256 "$OLLAMA_BIN_SHA"
# Gerçek model kalite kıyası ve aday kabulünden sonra:
./model-factory.sh release select-staged "${ortak[@]}" "${aday[@]}" \
  --expect-active "${ILK_SHA}:Q4_K_M"
# Önceki sürüm de aynı işlemle ayrı bir depoya hazırlanmış olmalı:
./model-factory.sh release rollback-staged "${ortak[@]}" \
  --expect-active "${YENI_SHA}:Q5_K_M"
```

İlk seçim için `--expect-active none` kullan. Aktarımda yalnız sabit yerel
Modelfile ve özeti eşleşen GGUF kullanılır. Geçici süreç sistemin belirlediği
bir loopback portunda çalışır ve işlem sonunda kapanır; varsayılan servis,
dış ağ, otomatik model çekme veya yetki yükseltme kullanılmaz. Paket, gerçek
tek belirteçlik üretimden ve GGUF/manifest özeti doğrulanmadan yayımlanmaz.
Bu mekanik kabul, yanıt kalitesi veya gecikme kabulü değildir. Başarısız
hazırlık, seçme ya da geri alma önceki işaretçiyi değiştirmez. Tamamlanmadan
kesilen işlemden kalan, kayda alınmamış bir depoyu araç benimsemez veya
silmez; inceleyip ayırdıktan sonra yeni özel kökle tekrar dene.

Seçilen modeli mevcut Ollama hizmetine dokunmadan çalıştır:

```bash
./model-factory.sh release serve-selected "${ortak[@]}" \
  --expect-active "${YENI_SHA}:Q5_K_M" --port 11439 --ready-timeout 60 \
  --ollama-binary "$GUVENILIR_OLLAMA" --ollama-sha256 "$OLLAMA_BIN_SHA"
```

Bu ön plan komutu, özel depodaki hazırlanmış seçimi ve sabit yürütücüyü
doğrular. Ollama, aynı özel dosya sistemindeki bağımsız geçici çalışma
kopyasında yalnız `127.0.0.1:11439` adresine bağlanır. Reflink yoksa
modelin bir ek kopyası kadar boş alan gerekir. Varsayılan/etkin Ollama
deposu değişmez; ortamdan proxy, bulut anahtarı veya port ayarı alınmaz.
Komut ilk JSON satırını çalışan sürecin etiketi ve manifest özeti
eşleşmeden yazmaz. Bu hazır bildirimi gerçek sohbet kalitesi ölçümü değildir.
Aynı makinede ve aynı güven sınırındaki süreçlerle kullan; çıplak Ollama
portunu ağa açma. Komut sabit CPU profili kullanır, GPU kabulü ayrı kalır.

Çıktıdaki `ollama_tag` ve `ollama_manifest_sha256` değerlerini kullanarak,
başka bir terminalde mevcut kurulu **adayın** `check-release` komutuna
`--ollama-port 11439 --model "$TAG" --local-chat-preload-sha256 "$PIN"` ver.
Geçerli AURA cihaz anahtarı ile bilinen kısa Türkçe yanıtı doğrula. Canlı
dağıtım veya geçiş kendiliğinden yapılmaz.

Çalışırken seçim kaydı kilitlidir; değişiklik gerekiyorsa önce AURA adayını,
ardından bu komutu Ctrl+C veya SIGTERM ile durdur. Alt süreç ve geçici kopya
normal kapanışta temizlenir. İstenen etkin kimliği yeniden doğrulayıp
`rollback-staged --expect-active ...` ile geri al, sonra eski kimlikle
`serve-selected` çalıştır. Ani güç kaybı veya SIGKILL sonrası kalan
geçici kopyayı araç tekrar benimsemez; önce sürecin kapandığını doğrula.

### Seçili GGUF ile onaylı tek GPU işi

Etkin ve daha önce hazırlanmış Q4/Q5 sürümünü özel bir çıkarım işiyle
bağlamak için tam AURA kaynak paketinden aşağıdaki akışı kullan. İş dosyası,
etkin aktarım kimliği ve çalışma zamanı ayrı ayrı doğrulanır; model etiketi,
Ollama manifest özeti ve bağlam boyutu doğrulanmış kayıttan alınır, elle
tekrar yazılmaz.

```bash
# İki dizin de Linux dosya sisteminde, bu kullanıcıya ait ve 0700 olmalı.
# KIRA aynı GPU'yu kullanan Model Factory eğitimi/pull-batch ile aynı dizin.
python3 ../local_gpu_handoff.py prepare --directory "$IS" < "$TEK_ISTEK_JSON"
# Yukarıdaki JSON'da yalnız message alanı bulunur; ayrıntıyı kontrol et.
# Hazırlama çıktısından IS_SHA değerini bağımsız olarak al.
./model-factory.sh release infer-selected-gpu --store-root "$OZEL_ADAY_DEPOLARI" \
  --expect-active "${YENI_SHA}:Q5_K_M" --job-directory "$IS" --request-sha256 "$IS_SHA" \
  --gpu-lease-dir "$KIRA" --port "$GPU_LOOPBACK_PORT" --max-vram-mib "$ONAYLI_VRAM" \
  --max-tokens 128 --timeout 45
# Çıktı metin değil sonuç özetidir; onaylanan özeti kullanarak özel dosyayı aç:
python3 ../local_gpu_handoff.py read --directory "$IS" --request-sha256 "$IS_SHA" \
  --result-sha256 "$SONUC_SHA"
```

Bu komut Ollama başlatmaz, model çekmez, ısıtmaz ve CPU'ya düşmez. Önce ekip
tarafından bağımsız başlatılmış, yalnız loopback'te dinleyen, sabit aday
deposunun ayrı kopyasını kullanan ve aynı güven sınırındaki GPU Ollama
sürecinde **aynı etiket ve manifest** önceden yüklenmiş olmalıdır.
`serve-selected` CPU profili bu iş için kullanılmaz. Aktif seçim, depodaki
makbuz, yerel model özeti, onaylanan bağlam ve Ollama'nın bildirdiği VRAM
uyuşmazsa iş dosyası okunmaz. İşçinin gönderim öncesi ve sonrası kontrolleri
ayrıca geçmelidir; başarısızlıkta sonuç yayımlanmaz. VRAM ölçümü donanımsal kota/tepe kullanım ispatı değildir.
Yalnız bu hesapta güvenilen, özel Ollama uç noktasını kullan; çıplak portu
paylaşma. Seçim ve aktarım dosyaları değişmez; sonuç mevcut iş dosyasının
üstüne yazılmaz.

Aynı Factory etiketi, ayrıca açıkça onaylanmış mevcut TLS iş aktarımında veya
toplu GPU planında kullanılabilir. Bu aktarım için eski kurallar geçerlidir:
işe ve profile özel onay, cihazlar arasında paylaşılan model manifest özeti,
uç nokta sertifika özeti ve gizli kanal anahtarı ayrı ayrı gereklidir.
İki makinede birbirinden farklı derlenmiş model manifestlerini birbirinin
yerine kullanma.

### Eğitim ilerlemesi ve kaynak kullanımı

Eğitim başlatıldıktan sonra başka bir terminalde, eğitimde kullandığın aynı
Linux çalışma diziniyle:

```bash
./model-factory.sh progress --run-dir "$EGITIM_DIZINI"
```

Bu komut modeli açmaz ve GPU gerektirmez. Özel 0600 kipli yerel kayıtta son
denemenin optimizer adımı, toplam adım, devam edilen checkpoint, geçen süre,
son eğitim/doğrulama kaybı ve varsa PyTorch CUDA ayırıcısının tepe ayrılmış ve
rezerve baytları bulunur. Bu iki sayaç kartın toplam VRAM kullanımını kapsamaz.
Süre doğrulanmış veri hazırlığından sonra başlar; model yükleme, eğitim ve
adapter kaydını içerir. Eğitim hiçbir kullanıcı metni, veri dosyası yolu veya
model parçası adını bu kayda yazmaz.

Kayıt başlarken ve periyodik ölçümlerde atomik yenilenir; Ctrl+C, başarısızlık,
CUDA bellek hatası ve adapter kaydı ayrı durumlar olarak yazılır. Güç kesintisi
veya SIGKILL son örneği `running` bırakabilir; bu durum işlemin hâlâ çalıştığını
kanıtlamaz. Devam ederken yeni denemenin saati ve sayaçları ayrı başlar.

### Tam bir checkpoint'te planlı duraklatma

İş istasyonunda eğitim denemesi yapıyor veya bilgisayarı kapatacak bir zamanı
planlıyorsan, kesme sinyali yerine `--pause-after-checkpoint` kullanabilirsin.
Bu seçenek toplam adım sayısını ya da optimizer planını değiştirmez. Örnekte
aynı mevcut onaylı Parquet ve aynı eğitim seçenekleri iki komutta da kullanılır:

```bash
ORTAK=(--dataset "$PARQUET" --dataset-sha256 "$PARQUET_SHA" \
       --allow-license "$ONAYLI_LISANS" --run-dir "$EGITIM_DIZINI" \
       --steps 20 --save-steps 5)
./model-factory.sh train "${ORTAK[@]}" --pause-after-checkpoint 5
./model-factory.sh progress --run-dir "$EGITIM_DIZINI"
./model-factory.sh train "${ORTAK[@]}" --resume-step 5
```

İlk komut yalnız doğrulanmış optimizer, zamanlayıcı, RNG ve gerekiyorsa FP16
scaler checkpoint'i tamamlandıktan sonra başarıyla `checkpoint_paused` döndürür.
Bu aşamada nihai adapter oluşmaz. Duraklatma adımı, kaydetme aralığının katı,
toplamdan küçük ve devam adımından büyük olmalı. İkinci eğitim çağrısında
`--resume-step` için ilk çıktının `resume_step` değerini kullan ve diğer tüm
ayarları aynı bırak. Önceki uyarı geçerlidir: gerçek GPU kabulü ayrı yapılır.

### BF16 ve Importance Matrix'i bir kez hazırlayıp tekrar kullanma

Uzun bir GGUF üretimi iki ayrı iş olarak yürütülebilir. İlk komut mevcut
birleşik model ve onaylı Parquet ile gerçek BF16 GGUF ve Importance Matrix
üretir. Bunlar yerel, özel (0700) bir dizine saklanır. Ham kalibrasyon metni
saklanmaz. Bu dizini Oracle'a aktarma veya paylaşma.

```bash
./model-factory.sh gguf prepare \
  --llama-src "$LLAMA_KAYNAK" --build-dir "$LLAMA_DERLEME" \
  --merged "$BF16_BIRLESIM" --dataset "$PARQUET" \
  --dataset-sha256 "$PARQUET_SHA" --allow-license "$ONAYLI_LISANS" \
  --output "$YENI_OZEL_HAZIRLIK"
# İkinci komut için ilk komutun çıktısındaki preparation_sha256 değerini kullan.
./model-factory.sh gguf quantize-prepared \
  --prepared "$YENI_OZEL_HAZIRLIK" --preparation-sha256 "$HAZIRLIK_SHA" \
  --build-dir "$LLAMA_DERLEME" --output "$YENI_AKTARIM"
```

İkinci komut Parquet'i veya birleşik modeli yeniden açmadan Q4_K_M ve Q5_K_M
üretir ve mevcut SHA-256 aktarım manifestini yazar. Başarısız bir nicemlemeden
sonra özel hazırlığa dokunmadan yeni bir aktarım dizinine tekrar deneyebilir veya
`--runtime-context` değerini değiştirebilirsin. Aktarım için yalnız ikinci
komutun yayımladığı dizini kullan. Tek seferlik `gguf quantize` akışı da çalışır.

Birleştirme ve GGUF çıktısı, (özel geçici dosyaları ayırdıktan sonra)
aynı yerel dosya sisteminde tek atomik adımda yayımlanır. İşlem yayın
öncesi zorla kesilirse aynı `--output` yoluyla yeniden deneyebilirsin;
tamamlanmış ya da başkası tarafından oluşturulmuş bir hedefin üzerine
yazılmaz. Zorla sonlandırma hedefin üst dizininde özel, gizli
`.aura-gguf-*` çalışma kalıntısı bırakabilir. Bu dizini aktarım çıktısı
olarak kullanma ve aktif üretim sürerken dokunma. `quantize-prepared`
ile yeniden denerken önceki doğrulanmış BF16/imatrix hazırlığını aynen
kullanabilirsin.

### 4B modelden önce gerçek CUDA çalıştırma denemesi

Owner, mevcut D: üzerindeki ayrı `AURA-Model-Factory` WSL2 ortamında ve
`init` bağımlılıkları hazırken şu tek komutu bilerek çalıştırabilir:

```bash
./model-factory.sh cuda-smoke
```

Bu komut ağırlık veya veri indirmez; onaylı eğitim verisini de açmaz. Geçici küçük
bir Qwen3 modeli ve sabit token dizileriyle asıl eğitimdeki NF4 katmanını,
LoRA güncellemesini, PagedAdamW8bit optimizer adımını ve checkpoint kaydını
gerçek CUDA üzerinde dener. FP16 kullanıldığında scaler checkpoint'i de
doğrulanır. Geçici ağırlıklar ve checkpoint normal kapanışta silinir; mevcut
eğitim dizinlerine, Ollama'ya veya 4B modeline dokunulmaz.

Başarı çıktısı `cuda_nf4_smoke_pass_not_4b_accepted` durumunu, seçilen hassasiyeti,
işlem süresini ve başlangıç/tepe CUDA bellek sayaçlarını verir. GPU görünmüyorsa
CPU'ya düşmez ve başarı raporu vermez. Bu, küçük gerçek CUDA işinin kanıtıdır;
4B modelinin GPU'ya sığdığının, onaylı Parquet ile tamamlandığının veya GGUF
çıktısının kalitesinin kanıtı değildir.

Küçük adım geçerse ve sabit 4B snapshot zaten yereldeyse, ilk Parquet
denemesinden önce 6 GB kartta en kısa pencereyi ölç:

```bash
./model-factory.sh cuda-fit --max-length 128
# İlk deneme geçerse ve gerçek eğitimde 512 token kullanılacaksa:
./model-factory.sh cuda-fit --max-length 512
```

Daha önce oluşturduğun ortak GPU kira diziniyle `--gpu-lease-dir` kullanabilirsin.
Bu işlem ağırlık indirmez veya onaylı veri açmaz: sabit 4B snapshot'ı NF4 olarak
yükler, seçilen uzunluktaki sentetik token dizisinde gerçek LoRA optimizer
adımı ve geçici checkpoint çalıştırır. Sonuç `cuda_4b_one_step_fit_not_training_accepted`,
başlangıç/tepe CUDA belleği ve hassasiyeti raporlar. Gerçek eğitim dizini veya
adapter yayımlamaz. CUDA bellek hatasında başarı raporu vermez ve CPU'ya geçmez.
Bir uzunluğun geçmesi, daha uzun pencereyi, Parquet doğrulamasını, devam
etmeyi, GGUF'u ya da model kalitesini doğrulamaz. Gerçek eğitimde
`--max-length` değerini açıkça ver ve Parquet'te etiketli içeriğin
kırpılmadığını kontrol et; ardından kısa planlı checkpoint ve ayrı değerlendirme
yap.

### Eğitim ve yerel çıkarım için ortak GPU kilidi

Aynı Linux/WSL2 ortamındaki eğitim ve GPU çalışanı bir kart kullanıyorsa
yerel dosya sisteminde kendine ait, daha önce oluşturduğun 0700 izinli
**tek ortak dizini** ikisine de ver. Bu dizini iş ve checkpoint
dizinlerinden ayrı tut; işlemler sürerken yeniden adlandırma veya değiştirme.

```bash
./model-factory.sh cuda-smoke --gpu-lease-dir "$ORTAK_GPU_KIRA_DIZINI"
./model-factory.sh train "${ORTAK[@]}" --gpu-lease-dir "$ORTAK_GPU_KIRA_DIZINI"
# Aynı kartı kullanan mevcut local_gpu_exchange.py pull komutuna da:
#   --gpu-lease-dir "$ORTAK_GPU_KIRA_DIZINI"
```

Dizin meşgulse eğitim veya NF4 denemesi, GPU ve veri bağımlılıklarını
açmadan başlatılmaz. Eğitim bu seçeneği verdiğinde aynı Linux çekirdek
kilidini checkpoint ve LoRA kaydı bitene kadar tutar; GPU çalışanı da
bu sırada yeni isteği çekmez. Bağlantılı, başka hesaba ait, özel olmayan
veya `/mnt` altındaki dizinler kabul edilmez; komut bu dizini oluşturmaz,
değiştirmez ve içine dosya yazmaz.

Bu, aynı çekirdek ve yerel dizini paylaşan programlar için isteğe bağlı
iş birliğidir. Ayrı makinelerdeki veya ayrı WSL ortamlarında aynı görünen
yollar ortak bir kilit değildir. Doğrudan Ollama çağrıları, kayıtlı boştaki
modellerin GPU belleği veya bu protokole katılmayan uygulamalar yönetilmez.
Fiziksel GPU eğitimini ve ölçülen bellek kullanımını ayrıca doğrula.

### Tamamlanan eğitimden tek komutla aktarım paketi

Aynı eğitimde kullanılan onaylı Parquet elindeyse, tamamlanan bir Model
Factory çalışmasını elle adapter yolu, lisans veya veri özeti kopyalamadan
paketleyebilirsin. Önce ayrı ve sabit llama.cpp derlemesi hazır olmalıdır:

```bash
./model-factory.sh gguf from-run --run-dir "$EGITIM_DIZINI" \
  --llama-src "$LLAMA_KAYNAK" --build-dir "$LLAMA_DERLEME" \
  --dataset "$AYNI_ONAYLI_PARQUET" --output "$YENI_AKTARIM"
```

`gguf from-run`, onaylı Parquet’in kalibrasyon satırlarını BF16 birleştirmesinden
önce sabit modelin tokenizer’ıyla hazırlar. Sekizden az kalibrasyon satırı veya
geçersiz veri varsa model ağırlıklarını yüklemeden durur. Geçen aynı metin
yerel, özel çalışma dizininde Importance Matrix adımına devredilir; aktarım
paketine girmez.

Asıl eğitim kilitliyken işlem başlamaz. Son checkpoint ve yayımlanmış
safetensors adapter, sabit temel model, onaylı Parquet özeti ve eğitimdeki
lisanslar birlikte kontrol edilir. Optimizer veya RNG durumunu açmaz.
BF16 birleştirme geçicidir; mevcut eğitim, model ve veri değiştirilmez.
Tam modeli yükleyen BF16 işlemi ayrı, çevrimdışı bir alt süreçte çalışır.
Alt süreç sonlanmadan dönüştürme veya imatrix başlamaz; böylece BF16
birleştirmesindeki bellek tahsisleri sonraki aşamaya taşınmaz. Birleştirmenin
kendi tepe RAM gereksinimi değişmez. Birleştirme başarısız olursa sonraki
aşama çalışmaz ve aktarım yayımlanmaz.
Q4_K_M/Q5_K_M, Modelfile'lar ve doğrulanabilir aktarım manifesti üretilir.
Uzun işlerde birleşim ve kalibrasyonu nicemlemeden ayırmak için aynı
komuta `--prepare-only` ekle ve `--output` olarak yeni bir özel hazırlık
dizini seç. Aynı tamamlanmış eğitim ve onaylı Parquet kontrolleri uygulanır.
Komutun verdiği `preparation_sha256` değerini bağımsız olarak sakla:

```bash
./model-factory.sh gguf from-run --prepare-only --run-dir "$EGITIM_DIZINI" \
  --llama-src "$LLAMA_KAYNAK" --build-dir "$LLAMA_DERLEME" \
  --dataset "$AYNI_ONAYLI_PARQUET" --output "$YENI_OZEL_HAZIRLIK"
./model-factory.sh gguf quantize-prepared --prepared "$YENI_OZEL_HAZIRLIK" \
  --preparation-sha256 "$HAZIRLIK_SHA256" --build-dir "$LLAMA_DERLEME" \
  --output "$YENI_AKTARIM"
```

Nicemleme kesilirse yalnız ikinci komutu yeniden çalıştır; BF16
birleştirme ve imatrix üretimi tekrarlanmaz. Hazırlık için BF16 GGUF ve
imatrix'i saklayacak disk alanı ayır. İsteğe bağlı
`--q4-resume-dir "$OZEL_UST_DIZIN/q4-devam"` ile biten Q4_K_M dosyası,
Q5_K_M başlamadan önce ayrı bir özel dizinde saklanır. Üst dizin sana
ait 0700 izinli olmalı. İş kesilirse aynı hazırlık özeti, derleme,
iş parçacığı sayısı, devam dizini ve yeni/boş aktarım hedefiyle
komutu yinele. Başarılı Q4 aynen kullanılır; yarım Q5 baştan yapılır.
Hedefe ancak iki GGUF ve doğrulanabilir manifest birlikte yayımlanır.
Devam dizini yalnız yerel kullanım içindir ve bağımsız Q4 kopyası kadar
ek disk ister. Özel hazırlık ve devam dizinlerini aktarma.
Hiçbir seçenek kendiliğinden Ollama'ya yüklemez, Oracle'a aktarmaz veya
model kalitesini kabul edilmiş saymaz.

### Türkçe değerlendirmeyi yayımlanan GGUF'a bağlama

Önce temel modeli ve adayın inceleme etiketini açıkça yerel Ollama'ya kur.
Adayın etiketini, aktif sürümü değiştirmeden `release candidate` çıktısından al.
Ollama'nın kurulu model özeti, GGUF bayt özeti ve aktarım manifest özeti
farklı kimliklerdir; birini ötekinin yerine kullanma.

```bash
./model-factory.sh evaluate \
  --cases "$AYRI_TURKCE_TEST" --cases-sha256 "$TEST_SHA" \
  --baseline-tag "$TEMEL_ETIKET" --baseline-digest "$TEMEL_OLLAMA_SHA" \
  --candidate-tag "$ADAY_ETIKET" --candidate-digest "$ADAY_OLLAMA_SHA" \
  --candidate-transfer "$ADAY_AKTARIM" --candidate-transfer-sha256 "$AKTARIM_SHA" \
  --candidate-quantization Q4_K_M
```

Bu seçenekler birlikte verildiğinde değerlendirme yerel aktarım baytlarını
doğrular. Ayrıca başlamadan ve bitince kurulu etiketin
[Ollama'nın ürettiği Modelfile](https://github.com/ollama/ollama/blob/main/docs/modelfile.mdx)
içindeki yerel model blob SHA-256'sını ve nicemlemesini karşılaştırır.
Uyuşmayan blob, ilave adapter veya desteklenmeyen temsil sonuç üretmez.
Temel ve aday aynı onaylı Türkçe test örneklerinden geçer; raporda yalnız
toplu sonuçlar ve özetler vardır. Kabul eşiği veya kritik vaka düşerse inceleme
gerekir. Sonuç başarılı olsa bile model, sunucu yapılandırması veya aktif
etiket otomatik değiştirilmez; sonuç bu örnek kümesinin dışına genellenmez.

İki model aynı anda belleğe sığmıyorsa isteğe bağlı
`--evaluation-order model-major` kullan. Önce temel model bütün vakaları,
ardından aday aynı vakaları çalıştırır. Böylece her vaka çiftinde model
değiştirmek gerekmez. İki modelin kimliği her vaka öncesinde ve sonrasında
doğrulanır; test kümesi, seçenekler ve kalite ölçütleri değişmez. Varsayılan
`paired` sıralaması model sırasını dengeler. Bloklu çalışmanın sürelerini
varsayılan sıralamanın süreleriyle modelin kendi hızını kıyaslamak için
kullanma; belleğe yükleme süreleri farklı dağıtılır. Rapor kullanılan
sıralamayı belirtir. Bu seçenek model kurmaz, kaldırmaz veya seçmez.

Otomatik eşleşmenin yanlış negatiflerini incelemek için isteğe bağlı
`--private-review-output "$OZEL_DIZIN/yeni-inceleme.ndjson"` ekle. Linux’ta
sana ait 0700 izinli dizinde, var olmayan 0600 kipli bir dosya oluşturur.
Model özetleri son kez doğrulanmadan dosya yayımlanmaz. En az bir modelin
geçemediği satırlarda vaka kimliği, kritik vaka bilgisi, iki modelin hükmü
ve en fazla 2048 karakterlik yanıtı yer alır; kesilen alıntı işaretlenir.
Çıktıya ayrı istem veya beklenen yanıt alanı konmaz ama model yanıtı
bunları tekrar edebilir. Dosyayı paylaşma; toplu rapor dışında varsayılan
olarak hiçbir yanıt kaydedilmez. İnceleme dosyası puan veya etkin sürümü
değiştirmez.

Sıfırdan başlarken kaynak indirme ve araç derlemeyi tek komutta yap:

```bash
install -d -m 700 "$OZEL_LLAMA_CALISMA"
./model-factory.sh gguf setup-tools --workspace "$OZEL_LLAMA_CALISMA" --jobs 2
LLAMA_KAYNAK="$OZEL_LLAMA_CALISMA/llama-source"
LLAMA_DERLEME="$OZEL_LLAMA_CALISMA/llama-tools"
```

Derleme yarıda kalırsa aynı komutu yeniden çalıştır. Doğrulanan kaynak
tekrar indirilmez; doğrulanmış ve çalıştırılabilir araçlar da tekrar
derlenmez. Uyuşmayan kaynak veya araçlar otomatik düzeltilmez ve üzerine
yazılmaz. Başarılı sonuç yalnızca CPU dönüştürme araçlarının hazır olduğunu
gösterir, eğitim veya CUDA kabulü değildir.

`gguf build --llama-src … --build-dir …` artık CMake çalışma dosyalarını
ve yarım derlemeyi nihai dizine koymaz. Başarılı derlemede yalnız iki
çalıştırılabilir araç (`bin/llama-imatrix`, `bin/llama-quantize`) ve
`aura-build.json` özeti birlikte görünür. Derleme kesilirse ve nihai hedef
oluşmamışsa aynı yeni hedefle tekrar çalıştır; mevcut bir hedefe hiçbir
zaman yazılmaz. Zorla sonlandırma, ayrı bir özel geçici dizin bırakabilir.
Bu bir derleme önbelleği değil, `gguf prepare` ve `gguf from-run` için
kullanıma hazır doğrulanabilir araç paketidir.

### Tek onaylı işi, geçici NVIDIA Ollama süreciyle çalıştır

Ayrı GPU sunucusunu başlatmak yerine, tam AURA kaynak ağacında etkin ve
önceden doğrulanmış Q4/Q5 modeli bir defaya özel başlatabilirsin. Bu akış yalnız
güvenilen tek kullanıcılı Linux/WSL2 makinesi içindir: geçici Ollama portu
yalnız loopback'tedir; Ollama bu yerel porta ayrı kimlik doğrulama uygulamaz.
`nvidia-smi --query-gpu=uuid --format=csv,noheader` çıktısından tek bir NVIDIA
UUID seç. Aynı GPU'yu kullanan tüm AURA işleri için **aynı özel kira dizinini**
ver. GPU, sürücü ve Ollama'nın yerel CUDA çalışma zamanı önceden hazır olmalı.
Kurulum veya sürücü değişikliği yapılmaz.

```bash
./scripts/model_factory/model-factory.sh release run-selected-cuda-job \
  --store-root "$STORE_ROOT" --expect-active "$ACTIVE" \
  --ollama-binary "$OLLAMA_BIN" --ollama-sha256 "$OLLAMA_SHA256" \
  --gpu-uuid "$GPU_UUID" --gpu-lease-dir "$GPU_LEASE_DIR" \
  --job-directory "$JOB_DIRECTORY" --request-sha256 "$APPROVED_REQUEST_SHA256" \
  --max-vram-mib 6144 --max-tokens 128 --allow-empty-preload
```

`--allow-empty-preload` özel isteği göndermeden yapılacak model yüklemesine
açık onaydır. VRAM değeri fiziksel tahsis tavanı değildir: yükleme sırasında
sürücü daha fazla bellek isteyebilir. Yükleme sonrasında ölçülen VRAM izinli
aralıkta değilse veya dosya/etiket/bağlam uyuşmuyorsa özel istek açılmaz;
CPU'ya sessizce geçilmez. Normal başlatma ve iş akışında lease tutulur, sonrasında
geçici depo silinir ve sunucu kapatılır. Yalnız özel `result.json` dosyası
kalır. CUDA'nın görünen aygıtı UUID ile sınırlandırılır; Ollama VRAM bildirimi
tam GPU offload veya fiziksel UUID attestation kanıtı değildir. Zorla
öldürülme/makine kapanması sonrası işletimci geçici süreci ve boş kalan depoyu
kontrol etmelidir; Windows veya sistem servisi kalıcı olarak değiştirilmez.

### Bir eğitim durduğunda devam planını inceleme

GPU işçisi üzerinde, mevcut özel çalışma klasörünün hangi adımdan devam
edebileceğini CUDA kullanmadan ve ağırlık/parquet içeriklerini açmadan sınamak için:

```bash
./model-factory.sh plan-resume --run-dir "$RUN" --resume-step 5 \
  --run-identity-sha256 "$ONAYLI_CALISMA_SHA256" --dataset-sha256 "$ONAYLI_PARQUET_SHA256"
```

Çalışma özeti, daha önce gözden geçirilmiş `aura-run.json` dosyasının ham SHA-256
değeridir (`sha256sum`). Girdi pinleri operatör tarafından sağlanır; komut dosyaları
veya checkpoint'i başka makineye taşımaz. Özel çalışma kilidi başka bir eğitime
aitse, adapter yayımlanmışsa, daha yeni bir checkpoint varsa veya hazır işaretleri
eksikse plan verilmez. Başarılı JSON içindeki `train_arguments` gözden geçirme
içindir; otomatik çalıştırılmaz. Devam etmek için mevcut `train` komutuna
ayrıca çalışma dizini ve onaylı Parquet yolu verilir. Gerçek eğitim CUDA,
veri ve çalışma kimliği kontrollerini yeniden yapar.

Devam planı ayrıca adapter, optimizer, zamanlayıcı, rastgele sayı durumu,
eğitmen durumu ve gerekiyorsa FP16 scaler dosyalarının baytlarını tek bir
`checkpoint_sha256` değerine bağlar. Yeni makinedeki özel çalışma kopyasını
doğrulamak için önceki, ayrı doğrulanmış özeti aynı `plan-resume` çağrısına
`--checkpoint-sha256 "$ONAYLI_NOKTA_SHA256"` olarak ver. Planın ürettiği
`train_arguments` içindeki bu pini değiştirme: `train` devam kilidini
aldığında checkpoint'i açıp eğitim durumunu yüklemeden önce baytları yeniden
doğrular. Özet bir kaynağın güvenilir olduğunu kanıtlamaz; yalnız kendi
güvenilir eğitiminden gelen checkpoint'i kullan. Mevcut pinsiz devam
komutları uyumluluk nedeniyle korunur.

### İsteğe bağlı ön token dosyası

Onaylanmış Parquet ve kaynağı doğrulanmış yerel model kullanın. Önce kendi
Linux çalışma alanınızda kullanıcıya özel bir dizin oluşturun (`chmod 700`).
`model-factory.sh prepare-pretoken-cache --dataset <Parquet>
--dataset-sha256 <onaylı SHA> --allow-license <lisans> --max-length 512
--output <özel dizin>/tokens.json` CUDA veya eğitim başlatmaz. Çıkan SHA-256'yı
güvenilen bir yerde tutun; dosyayı haricen paylaşmayın, özel eğitim tokenları içerir.
Eğitim ayrıca onaylandığında mevcut `train` komutuna `--pretoken-cache <dosya>
--pretoken-cache-sha256 <güvenilen SHA>` ekleyin. Bu iki seçenek birlikte verilmezse
önbellek kullanılmaz veya eksik eşleşme reddedilir. Eğitim, önbellek kullanırken de
onaylı Parquet özeti, lisanslar, satır hizası ve maskeleri doğrular. Dosya değişikliği,
farklı kaynak/tokenizer/bağlam veya kayıp özeti hata verir; sessizce kaynak değiştirmez.

### İsteğe bağlı 512-token eğitim düzeni

Varsayılan eğitim yolu değişmedi. A10 için [bütçeli CUDA sığma ve profil
seçimi](GPU-GUARD.tr.md) yönergesine bak. Yeni eğitim düzenleri aynı Parquet,
ağırlık SHA-256, lisans ve checkpoint onay sınırını kullanır. Paketli FA2 512
ile sınırlı; mevcut 2048 sınırı genişletilmedi. İlk ekran/test, gerçek Oracle
kaynağı veya model kalitesi onayı yerine geçmez.

Varsayılan dil izni yalnız `tr` ve mevcut Türkçe çalışma/önbellek kimliği
değişmez. Çok dilli Parquet için hazırlama, doğrulama, planlama, ön token ve
eğitim aşamalarında aynı izin setini açıkça belirtin; örneğin
`--allow-language tr --allow-language en`. İzinler yalnız `tr en de es fr it pt`
kodlarından oluşur; seçenek kullanıldığında Türkçe otomatik eklenmez.
Devam planı izinleri onaylanmış çalışma kaydından tekrar üretir. Doğrudan
GGUF kalibrasyonunda izinleri açıkça verin; `from-run` bunları çalışma
kimliğinden alır. Bu seçenekler dil beyanını denetler; lisans, gizlilik,
veri kapsamı veya eğitim yetkisi vermez.
