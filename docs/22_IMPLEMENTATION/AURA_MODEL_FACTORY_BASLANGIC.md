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
birebir özetleri denetler. Gerçek içerik SHA-256 doğrulaması, semantik
sızıntı kontrolü ve Parquet+ZSTD dönüşümü henüz dahil değildir. Sohbet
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
