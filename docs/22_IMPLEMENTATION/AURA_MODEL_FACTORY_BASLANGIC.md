# AURA Model Factory: yerel başlangıç denetimleri

Bu paket eğitim ortamı kurmaz ve Oracle AURA Core bağımlılıklarına ekleme
yapmaz. Windows kayıt defterini, WSL yapılandırmasını ve depolama yollarını
yalnızca okur. Ağ üzerinden veri, model veya çıktı göndermez.

## 1. Windows ön kontrolü

PowerShell'de, depo kökünde örnek komut:

```powershell
py -3 -B scripts/model_factory/preflight.py --distro AURA-ModelFactory --min-free-gib 80
```

`AURA-ModelFactory` örnek addır; yalnızca bu iş için ayrılmış gerçek WSL2
dağıtım adını kullan. Betik dağıtım oluşturmaz, başlatmaz veya mevcut dağıtımı
silmez; D: üzerinde klasör de oluşturmaz. Geçici 80 GiB eşiği bir donanım kararı
değildir; seçilen model, merge ve nicemleme için tepe disk alanını ayrıca hesapla.

Denetimler: sabit yerel D: sürücüsü (ağ ve SUBST eşlemeleri reddedilir),
`D:\aura-model-factory` ve mevcut `input`/`output` dizinleri, kayıtlı WSL2
VHDX konumu, boşa çıkan disk alanı, `.wslconfig` swap ayarı ve NVIDIA sürücü
raporu. Junction, bağlı birim klasörü ve sembolik bağlantı gibi yeniden
yönlendirmeler kabul edilmez. Belgelenemeyen yollar ve varsayılan swap kabul
edilmez. Swap ya yapılandırmada kapalı ya da D: kökü altında mevcut normal
dosya olarak doğrulanmalıdır. Makineye veya proje dışına yazılmaz.

`host_checks_pass`, yalnızca bu salt okunur kontrollerin geçtiğini gösterir;
yeni WSL ayarlarının çalışan dağıtımda etkin olduğunu, CUDA'nın WSL içinden
erişilebilirliğini veya eğitimin GPU belleğine sığdığını kanıtlamaz. Eğitimden
önce bu üç kontrol ve iç Linux dizinlerinin doğru VHDX üzerinde olduğu ayrı
olarak doğrulanmalıdır. VHDX D: üzerinde olsa bile Linux içindeki bir bağlama
noktası başka bir diske gidebilir; bu betik WSL içinde bunları taramaz.
Eğitim için sanal ortam, model ağırlıkları, veri, önbellekler, checkpoint ve
geçici dosyalar yalnızca ayrılmış D: üstündeki VHDX'te veya belirlenmiş D:
klasörlerinde tutulur. Windows sistem bileşenleri için sıfır C: kullanımı
iddia edilmez. Sistem ayarını, WSL swap konumunu veya sürücüyü değiştirmeden
önce kullanıcıdan onay al.

## 2. Veri kümesi meta veri denetimi

Yerel proje alanında, **satır başına bir JSON nesnesi** sakla. Örnek bir
satırın biçimi aşağıda. Özet sahte test değeridir; gerçek kayıtla kullanılmaz:

```json
{"id":"tr-001","source_id":"original-lab","group_id":"topic-a","license":"CC0-1.0","approved":true,"privacy_reviewed":true,"split":"train","lang":"tr","content_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
```

```powershell
py -3 -B scripts/model_factory/dataset_manifest.py D:\aura-model-factory\input\manifest.ndjson --allow-license CC0-1.0
```

İzin listesini yalnızca gerçekten incelenmiş lisans kimlikleriyle hazırla.
`train`, `validation`, `test`, `calibration` desteklenir. Bir grup iki
kümeye dağılamaz; birebir içerik özeti yinelenemez. Kaynak kimliği anonim bir
yerel tanıtıcı olmalı. Denetleyici bütün eğitim verisini, lisansı, kullanıcı
onayını veya semantik tekrarları doğrulamaz; manifestteki bildirimleri ve
birebir özetleri denetler. İçerik SHA-256 doğrulaması ve Parquet+ZSTD
dönüşümü aşağıdaki ayrı hazırlama adımındadır; semantik sızıntı kontrolü
yapılmaz. Sohbet
geçmişini otomatik içeri aktarmaz. Veri, onay kanıtı ve model dosyalarını
depo dışında tut.

## Bu paketin testi

```sh
python -B -m unittest discover -s tests/model_factory -v
```

Testler sentetik depolama ve eğitim meta verileri kullanır; gerçek Windows
preflight, WSL/CUDA kabulü, QLoRA ve GPU eğitimi farklı kabul adımlarıdır.

## Onaylı eğitim verisini Parquet/ZSTD olarak hazırlama

Bu adım eğitimi başlatmaz, ağ bağlantısı kurmaz ve hiçbir metni terminale
yazdırmaz. İlk olarak D: üzerindeki doğrulanmış Model Factory ortamında ayrı
PyArrow bağımlılığını kur. AURA Core'un bağımlılıklarına ekleme.

```bash
python -m pip install 'pyarrow==21.0.0'
python scripts/model_factory/prepare_dataset.py \
  "$AURA_MF_ROOT/raw/reviewed.ndjson" "$AURA_MF_ROOT/datasets/reviewed.parquet" \
  --allow-license CC0-1.0
```

Her NDJSON satırı mevcut meta veri kapısının alanlarına ek olarak iç içe
`messages` dizisini taşır. `content_sha256`, dizinin UTF-8, sıralanmış JSON
anahtarlı, boşluksuz gösteriminin SHA-256 değeridir. Metin, baştaki/sondaki
boşluklar ve Türkçe karakterler değiştirilmez. Lisans, kullanıcı onayı ve
gizlilik incelemesi gerçek iş akışında doğrulanır; araç bu kayıtları doğrular
fakat hak sahipliği veya kişisel veri konusunda kendi başına karar vermez.

Çıktıda `split` sütunu korunur. `train`, `validation` ve `test` ayrı
gruplardan gelmeli; varsa `calibration` eğitim dışında tutulur. Sonraki
tüketiciler split filtresini açıkça uygulamalı. Başarılı çıkıştan önce satırlar,
ZSTD sıkıştırması ve içerik özeti diskten geri okunarak doğrulanır. Çıktı dosyası
daha önce varsa üzerine yazılmaz. Dosyalar, ağırlıklar ve kişisel örnekler
GitHub'a veya buluta gönderilmez.

### Veri seti teslimini tekrar doğrula

Hazırlama komutu, split sayılarına ek olarak tam Parquet dosyasının `sha256`
özetini döndürür. Bu özeti onayladığın hazırlama çıktısından al; hedefteki
dosyadan tekrar hesaplayarak beklenen değer yerine kullanma.

```bash
python scripts/model_factory/verify_dataset.py \
  "$AURA_MF_ROOT/datasets/reviewed.parquet" \
  --expected-sha256 ONAYLANAN_DOSYA_SHA256_DEGERI --allow-license CC0-1.0
```

Bu salt okunur adım ham NDJSON gerektirmez. Tam dosya özeti, Parquet/ZSTD
şeması, her konuşmanın içerik özeti, lisans/onay alanları ve split sızıntısı
kontrol edilir. Başarı çıktısı yalnızca dosya özeti ve split sayılarını taşır.
Bu bir dijital imza, kişisel veri taraması veya eğitim başlatma yetkisi değildir.

Eğitim planından önce aynı komuta `--check-prompt-overlap` ekle. Tam konuşma
özetleri farklı olsa bile aynı kullanıcı adımının iki kümeye sızmasını arar.
Türkçe harf büyüklüğü, Unicode NFC ve boşluk farkları eşit sayılır; noktalama
korunur. Dört sözcük ve 24 harf/rakamdan kısa genel ifadeler sayılmaz. Rapor
yalnızca küme ve küme çifti başına toplam verir; istemleri, kayıt kimliklerini
ve istem özetlerini yazmaz. Tekrar varsa veya bir kümede incelenebilecek hiç
istem yoksa araç 3 döndürür; giriş doğrulanamazsa 2. İstemi ve bağlı
konuşmaları aynı kümeye alarak yeni onaylı çıktı hazırla. Bu, yeniden
yazılmış istemleri ya da anlamca eş örnekleri saptamaz.


### Onaylı Parquet ile yerel deneme planı

Aşağıdaki adım eğitmen, model veya tokenizer başlatmaz ya da indirmez. Onaylı
SHA-256 ile Parquet'i tekrar doğrular ve standart çıktıya yalnızca sabit bir
profil, küme sayıları, UTF-8 boyut özeti ve plan özeti verir. Modelin tam
commit SHA'sını güvenilir model kaynağından ayrıca doğrula; planın model
sürümünü çevrimdışı biçim kontrolünden geçirmesi, gerçekten bulunduğunu
göstermez.

```bash
python -B scripts/model_factory/plan_training.py \
  "$AURA_MF_ROOT/datasets/reviewed.parquet" \
  --expected-sha256 ONAYLANAN_DOSYA_SHA256_DEGERI --allow-license CC0-1.0 \
  --model-revision ONAYLANAN_QWEN_40_HANELI_COMMIT_SHA \
  --min-train 8 --min-validation 2 --min-test 2 \
  --max-sequence-tokens 512 --microbatch 1 --accumulate 4 --epochs 1 --max-updates 200
```

- Özet, tek cihazda paketleme ve son partiyi atma olmadan, birikimi her
  epoch sonunda tamamlayacak **taslak** optimizasyon adımlarını hesaplar.
  Yalnızca train iş yüküne girer; validation, test ve calibration ayrı kalır.
  Küme veya adım bütçesi geçmezse plan üretilmez. Kesin aynı dosya, lisans
  listesi ve profil aynı `plan_sha256` değerini verir; imza ya da eğitim izni
  değildir. Kayıt kimlikleri, tekil kayıt özetleri ve metinler yazılmaz.
- UTF-8 özeti tokenizer veya chat template kullanmaz. 512 token ayarı profil
  hedefi, bayt dağılımı yalnızca inceleme işaretidir; kısa/uzun konuşmalar
  otomatik atılmaz. Gerçek tokenizer, özel mesaj işaretleri, taşma ve
  assistant-only etiket maskesi ayrı ölçülüp onaylanmalıdır.
- Bu komut bağımlılık yüklemez, dosya yazmaz, GPU/WSL denetlemez ve eğitmenin
  adım sayısını ya da 6 GB VRAM'e sığmayı garanti etmez. Gerçek koşu için ayrı
  yerel WSL/CUDA doğrulaması, ölçülmüş bellek ve bütçe, lisans/onay, sabit
  eğitim bağımlılıkları ve açık kabul gerekir. Özet, veri dosyasının özetini
  içerdiği için yerel Model Factory alanında kalmalı.

### Sabit Türkçe örneklerde tokenizer ve asistan etiketi

Model Factory ortamında ayrı, yüklenebilir paketler kullan. Bu doğrulayıcı
eğitim verisini veya ağırlıkları açmaz, Hugging Face istemcisiyle bağlantı
kurmaz ve model kodu yüklemez. Aynı onaylı Qwen commit'inden aldığın mevcut
`tokenizer.json` ile `tokenizer_config.json` dosyalarını ve önceden onaylanmış
SHA-256 özetlerini kullan. Kontrol edilen dosyadan yeni özet üretip beklenen
değer yerine koyma. Sabit commit etiketi bir kaynak/kimlik ispatı değildir.

```bash
python -m pip install --only-binary=:all: --no-deps \
  tokenizers==0.23.2 jinja2==3.1.6 markupsafe==3.0.4
python -B scripts/model_factory/verify_tokenizer.py \
  --tokenizer "$AURA_MF_ROOT/tokenizer/tokenizer.json" \
  --tokenizer-sha256 ONAYLANAN_TOKENIZER_SHA256 \
  --tokenizer-config "$AURA_MF_ROOT/tokenizer/tokenizer_config.json" \
  --config-sha256 ONAYLANAN_CONFIG_SHA256 \
  --model-revision ONAYLANAN_QWEN_40_HANELI_COMMIT_SHA \
  --max-sequence-tokens 512
```

Qwen'in [düz sohbet ayarları](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507/blob/main/tokenizer_config.json)
üç sentetik Türkçe konuşmada sınanır: tek dönüş, sistem mesajı ve birden fazla
dönüş, çok satırlı ve Türkçe karakterli metin. Onaylı şablon, araçlar kapalı
ve üretim başlangıç satırı olmadan işlenir. Etiketler tüm konuşmanın token
konumlarından çıkarılır; asistanın içerik alanı dışındaki her şey `-100`
olarak kalır. Bu testte rol işaretleri ve EOS da eğitim etiketine girmez.
Karma sınırda anlamlı asistan içeriği, eksik kapsam veya tokenizasyon sonrası
metin farkı varsa komut başarısız olur. Token sayısı planı aşarsa sessizce
kesmek yerine durur.

Çıktı toplam token, asistan etiketli token ve yok sayılan token sayılarını
içerir; metin, token kimlikleri veya dosya yolu içermez. Test, gerçek eğitim
verisinin sınırlarını, trainer/collator eşdeğerliğini, GPU'yu veya eğitim
başarısını kanıtlamaz. Eğitimden önce gerçek yerel collator maskesi, EOS
politikası ve güvenli taşma kuralı ayrı bir kabul testiyle doğrulanmalı.

### Collator: üç Türkçe örnekle parti ve padding sözleşmesi

Yukarıdaki tokenizer denetimiyle aynı dosyaları, onaylı SHA-256 değerlerini
ve aynı bağlam sınırını kullan. Bu ek komut yalnızca üç sabit sentetik
konuşmayı bir partiye alıp yerel referans sözleşmesini sınar:

```bash
python -B scripts/model_factory/verify_collator.py \
  --tokenizer "$AURA_MF_ROOT/tokenizer/tokenizer.json" \
  --tokenizer-sha256 ONAYLANAN_TOKENIZER_SHA256 \
  --tokenizer-config "$AURA_MF_ROOT/tokenizer/tokenizer_config.json" \
  --config-sha256 ONAYLANAN_CONFIG_SHA256 \
  --model-revision ONAYLANAN_QWEN_40_HANELI_COMMIT_SHA \
  --max-sequence-tokens 512 --pad-alignment 8
```

- Sağdaki boşluklar gerçek Qwen PAD tokenı ile doldurulur. Gerçek tokenların
  dikkat maskesi `1`, PAD maskesi `0`; PAD, kullanıcı/sistem metni, rol
  işaretleri ve EOS için etiket `-100` kalır. Yalnız asistanın içerik
  hedefleri etiketlenir ve bir konumlu nedensel kaydırma sonrası sayıları
  değişmemelidir. Boş, etiketlenebilir hedefi olmayan veya hizalama sonrası
  sınırı geçen örnek reddedilir; metin kesilmez, örnek atılmaz.
- Sonuçta satır başına gerçek/PAD token ve asistan hedefi sayıları ile üç
  referans dizisinin `synthetic_batch_sha256` özeti bulunur; diziler ve
  metinler terminale yazılmaz. Aynı varlık, örnek sırası ve hizalama aynı
  özeti üretmelidir. Gerekirse sonraki CPU tabanlı trainer kabul testi,
  aynı sentetik girdilerle kendi normalleştirilmiş tamsayı dizilerini
  `assert_candidate_parity` ile referans `input_ids`,
  `attention_mask` ve `labels` dizilerine bire bir karşılaştırabilir.
- Bu komut PyTorch/TRL başlatmaz, eğitim verisi veya model ağırlığı okumaz,
  dosya yazmaz. Geçen sonuç referans sözleşmesini doğrular; harici trainer
  eşdeğerliği, gerçek veri, eğitimin sonucu ve CUDA/VRAM hâlâ ayrı kabul
  adımlarıdır.

### Türkçe aday karşılaştırması (çevrimdışı, model çalıştırmaz)

Eğitimden ayrı tutulduğu doğrulanmış, onaylı Türkçe test vakalarını ve iki
model için **aynı ölçütle** ayrı ayrı verilmiş insan hükümlerini üç UTF-8
NDJSON dosyasında hazırla. Bu komut test kümesinin eğitimden gerçekten ayrı
olduğunu veya hükümleri kimin verdiğini doğrulamaz. Gerçek girdileri ve
özetlerini yerel tut; depoya koyma.

- Vaka alanları: `id`, `lang: "tr"`, `split: "test"`, `approved: true`,
  `privacy_reviewed: true`, `critical` (boolean). En az bir kritik vaka gerekli.
- Her hüküm satırı yalnızca `id` ve `passed` (boolean) içerir. İki dosya da
  aynı vaka kimliklerini eksiksiz ve birer kez kapsamalı.
- Her dosyaya önceden kaydedilen SHA-256 özetini ver; model yanıtı veya istem
  ekleme. Komut dosyaları değiştirmez ve ağ kullanmaz.

```sh
python3 scripts/model_factory/compare_evaluation.py \
  --cases cases.jsonl --cases-sha256 "$CASES_SHA256" \
  --baseline baseline.jsonl --baseline-sha256 "$BASELINE_SHA256" \
  --candidate candidate.jsonl --candidate-sha256 "$CANDIDATE_SHA256"
```

Çıktı toplamları ve girdi özetlerini verir, vaka kimliği veya içerik vermez.
Bir aday kritik vakayı geçemezse veya başlangıç sürümünün geçtiği bir vaka
bozulursa çıkış kodu 3 (inceleme gerekli); biçim veya kapsam hatasında 2.
Çıkış kodu 0 yalnızca verilen hükümler için gözlenen gerileme olmadığını
söyler; yayın veya gerçek model kalite onayı değildir.

### Kuantize adayın GGUF ön kontrolü (Linux/WSL, çevrimdışı)

Qwen3 adayını Ollama'ya eklemeden önce, güvenilir üretim kaydında sakladığın
**bağımsız** dosya özetini kullan. Yalnız aynı dosyadan o anda türetilen
özet, kaynağını doğrulamaz. Q4 ve Q5 adaylarını ayrı ayrı kontrol et:

```bash
python3 scripts/model_factory/inspect_gguf.py \
  --gguf /mnt/d/aura-model-factory/output/ADAY.Q4_K_M.gguf \
  --sha256 "$ONAYLI_GGUF_SHA256" --quantization Q4_K_M
```

Araç küçük uçlu GGUF v3, tek dosyalı qwen3 mimari etiketi, beklenen
`Q4_K_M` veya `Q5_K_M` dosya türü, tensör dizininin temel sınırları ve tam
dosya SHA-256 değerini kontrol eder. Dosya boyutu varsayılan 6144 MiB ile
sınırlıdır; `--max-mib` 1–16384 aralığında ayarlanabilir. Bu disk okuma
sınırıdır, VRAM ölçümü değildir. Sembolik bağlantılar ve bölümlü GGUF
reddedilir; araç dosya yazmaz, ağa çıkmaz, model yüklemez ve iç
üstveri değerlerini rapora dökmez. Kuantizasyon etiketi için
[llama.cpp türleri](https://github.com/ggml-org/llama.cpp/blob/master/include/llama.h)
referanstır. Başarı, tensör verilerinin eksiksiz/doğru olduğunu, tam olarak
4B/Instruct ağırlıklarını, lisansı, imatrix kullanımını, kaliteyi veya
sistem uyumunu doğrulamaz. Bunları üretim kaydı, gerçek yükleyici/kaynak
ölçümü ve sonrasında Türkçe eşli değerlendirme ile ayrı ayrı doğrula.

### İnceleme sonucunu aynı GGUF ve çalışma profiline bağla

`compare_evaluation.py` yalnız verilen iki hüküm listesini karşılaştırır.
Model devri öncesinde Linux/WSL'de daha sıkı denetimi kullan: İnceleyen kişi
iki çalıştırmanın aynı değerlendirme profiline göre yapıldığını ve kayıtların
doğru adaylara ait olduğunu kontrol ettikten sonra ayrı bir bağlama kaydı
hazırlar. İki JSON nesnesi içerik ya da kişisel veri değil, şu alanları taşır:

- **Profil**: `schema: "aura.model-evaluation-profile.v1"`,
  `runner_sha256`, `prompt_template_sha256`; tamsayı olarak `seed`,
  `context_tokens`, `max_output_tokens`, `temperature_milli`, `top_p_milli`
  ve `top_k`. Örnek ayarlar: 42, 4096, 512, 0, 1000 ve 40. Sıcaklık ve
  top-p değerleri binde ölçeğindedir. Runner kimliği, kullanılan diğer
  varsayılanları değiştirmeden yeniden oluşturabilmelidir.
- **Bağlama kaydı**: `schema: "aura.reviewed-model-evaluation.v1"`,
  `reviewed: true`, `quantization: "Q4_K_M"` veya `"Q5_K_M"`,
  `profile_sha256`, `cases_sha256`, `baseline_verdict_sha256`,
  `candidate_verdict_sha256`, `baseline_artifact_sha256` ve
  `candidate_gguf_sha256`. Özetler ilgili dosyaların tam baytlarından
  hesaplanır; `baseline_artifact_sha256` ise inceleyenin doğruladığı temel
  model dosyasının özetidir. Bağlama kaydının SHA-256 değerini aday dizininden
  değil, ayrı güvenilir inceleme kaydından al.

```bash
python3 -B scripts/model_factory/verify_evaluation_candidate.py \
  --binding evaluated.binding.json --binding-sha256 "$REVIEWED_BINDING_SHA256" \
  --profile evaluation.profile.json --gguf candidate.gguf \
  --cases cases.ndjson --baseline baseline.verdicts.ndjson \
  --candidate candidate.verdicts.ndjson
```

Çıkış 0: verilen hükümler, aday baytları ve profil eşleşti; verilen testlerde
gerileme görülmedi. Çıkış 3: gerileme veya başarısız kritik vaka var; toplam
puan artsa bile incelemeden ilerleme. Çıkış 2: dosya/pin/profil/şema geçersiz.
Özet çıktı vaka kimliği, dosya yolu, istem veya yanıt içermez. Bu komut yürütme
kaydı ya da imza değildir: Temel model dosyasını, runner'ı veya istem şablonunu
açmaz; profildeki ayarların gerçekten kullanıldığını doğrulamaz. Gerçek
yükleme, performans, lisans, model kalitesi ve dağıtım onayı için ayrı
doğrulamalar gerekir.

### İki kurulu modeli aynı Türkçe vakalarda çalıştır

`run_ollama_evaluation.py`, hazırlanmış hükümleri okumakla yetinmez; yerel
Ollama'da kurulu iki GGUF modeli aynı bağımsız, onaylı Türkçe test istemlerinde
çalıştırır. Önce güvenilen tek kullanıcılı makinede Ollama'nın bulut özelliğini
devre dışı bıraktığından ve sunucunun yalnızca loopback dinlediğinden emin
ol. Komut servis açmaz, model indirmez veya kaydetmez. Yalnız
[model listesi](https://docs.ollama.com/api/tags) ve
[sohbet](https://docs.ollama.com/api/chat) uçlarına `127.0.0.1` üzerinden
bağlanır. Bilinen uzak model alanı doluysa, biçim GGUF değilse veya model
etiketi ve özeti eşleşmezse istem göndermez.

Ayrı ve güvenilen kayıtlarından iki **Ollama manifest özetini** ve onaylı
test dosyasının tam SHA-256 değerini al. Ollama özeti GGUF dosyasının
SHA-256 değeriyle aynı şey değildir. Her JSONL satırı şu alanları taşır;
bu yalnızca yapay bir biçim örneğidir:

```json
{"id":"ornek-1","lang":"tr","split":"test","approved":true,"privacy_reviewed":true,"critical":true,"prompt":"Yalnızca dört yaz.","accepted_answers":["dört","4"]}
```

```sh
python3 -B scripts/model_factory/run_ollama_evaluation.py \
  --cases "$ONAYLI_TEST_JSONL" --cases-sha256 "$TEST_SHA256" \
  --baseline-tag "$TEMEL_ETIKET" --baseline-digest "$TEMEL_OLLAMA_SHA256" \
  --candidate-tag "$ADAY_ETIKET" --candidate-digest "$ADAY_OLLAMA_SHA256"
```

Küme 1–256 vaka olmalı ve en az bir kritik vaka içermeli. Kabul edilen
cevaplarla Unicode NFC, Türkçe harf ve boşluk farkını kaldırarak **tam
eşleşme** aranır. Varsayılan sıcaklık 0, ortak seed 42, bağlam 2048, azami
çıktı 128 tokendir; bunlar bit düzeyinde tekrar garantisi vermez. Model ve
vaka değiştirme, doğrulanmamış yanıt ve taşıma hatası 2; kritik hata, temel
modele karşı herhangi bir gerileme veya adayda yüzde 90'dan düşük geçiş
(`--min-candidate-pass-percent`) 3 döndürür. Raporda yalnızca toplamlar,
girdi özetleri ve istek süresi medyanı/P95 bulunur; istemler, yanıtlar ve
vaka kimlikleri yazılmaz. Süre ilk token ölçümü değildir; olası yükleme
süresini de içerir. Sunucunun kendi log politikasını bu araç değiştirmez.

Geçiş, yalnızca seçilen bilinen-yanıt kümesinde gerileme görülmediğini
gösterir. Serbest Türkçe yazım, güvenlik, konuşma kalitesi ve gerçek
donanım kabulü ayrıca gerekir. Yerel istemci Ollama'nın bildirdiği kurulu
model özetine güvenir; çalıştırılan ağırlıkların kriptografik kanıtı değildir.
