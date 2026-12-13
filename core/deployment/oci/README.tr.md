# Oracle Cloud Ampere A1: ilk AURA Core kurulumu

Bu profil **Ubuntu/Oracle Linux ARM64, 2 OCPU ve 12 GB RAM için başlangıç adayıdır**. GitHub ARM64 başlatma testi, gerçek OCI kapasitesini veya model gecikmesini doğrulamaz. Always Free için bu kılavuzun hedefi ayda 1.500 OCPU-saat ve 9.000 GB-saat, açılış diski dahil toplam 200 GB blok depolama sınırıdır; hesabındaki ana bölge kapasitesini ayrı doğrula. Core Linux'ta bir servis; Windows kamera, mikrofon ve HUD kullanıcının istemcisinde kalır. Derin/render, 27B yerel çıkarım, uzaktan dosya/masaüstü kontrolü ve herkese açık erişim bu profilde yok.

## 1. Makine ve bağımlılıklar

- OCI'de ana bölge içinde Always Free olarak işaretli Ampere A1, 2 OCPU, 12 GB ve ARM64 imajı seç. İşlemci mimarisini `uname -m` ile kontrol et: `aarch64` beklenir. x86 imaj veya makine seçme.
- Python 3.13 ve uv'yi güvenilir paket kaynağından kur. Test edilen AURA sürümünü, yazma yetkisi yalnızca kurulum hesabında olan **boş** `/opt/aura/JAS` hazırlık dizinine al. Paket bağımlılıklarını ayrıcalıksız kurulum hesabıyla kur; bağımlılık kurulumunu root olarak çalıştırma. Başka bir canlı kurulumun üzerine yazma.
- `/opt/aura/JAS/core` altından `uv sync --frozen --no-dev --python 3.13` çalıştır. Kurulumda mevcut kilit dosyasını değiştirerek sorun gizleme. Bu kilit isteğe bağlı ses yollarının çok büyük bağımlılıklarını da içerir; baştan disk alanını kontrol et. ARM64 wheel bulunmazsa söz konusu paketi ve hatayı kaydet. Çapraz çözümleme native çalışma testi değildir. İlk profil metin ağırlıklıdır. Bu kurulumda güvenilmeyen ses/video yüklemelerini açma.
- Kullanılacak Ollama örneğini ayrıca hazırla. İlk kapasite denemesinde küçük bir model kullan veya onaylı bir çıkarım hizmetine özel bağlantı kur. Sebepsiz model indirilmez; örnek ayar Ollama'yı veya modeli kurmaz. Ollama'nın kullandığı kaynaklar Core servis sınırına dahil değildir.

### İsteğe bağlı: sabit sürümden kaynak paketi hazırla

Onayladığın tam commit kimliğini kullanarak paketi, Git yüklü yerel
Linux hazırlık makinesinde oluştur. Komut çalışma kopyasındaki değişiklikleri,
indeks eklerini ve untracked dosyaları değil yalnızca o commit'in Git
nesnelerini okur. Commit içindeki sürüm kilidinin birleşik özetini ve
kilitli dosyaların tek tek özetlerini doğrular. Çıktı varsa üzerine yazmaz.

```sh
COMMIT='BURAYA_ONAYLANAN_TAM_40_HANELI_COMMIT'
BUNDLE="$PWD/aura-a1-source.tar.gz"
python3 core/deployment/oci/oci_a1_source_bundle.py --commit "$COMMIT" --output "$BUNDLE"
```

JSON çıktısındaki `archive_sha256` ve `bundle_manifest_sha256` değerlerini sakla. Arşivi kendi ortamına
taşıdıktan sonra, açmadan önce aynı değeri **güvendiğin ayrı bir kayıttan**
karşılaştır. Paket özeti tek başına imza değildir; kaynağın güveni ayrıca
doğrulanmalıdır. Aşağıdaki hedef, kurulum kullanıcısına ait hazırlanmış
**boş** dizindir; mevcut bir sürümün üstüne açma.

```sh
EXPECTED_SHA256='BURAYA_GUVENILIR_KAYITTAKI_64_HANELI_PAKET_OZETI'
(
  set -e
  printf '%s  %s\n' "$EXPECTED_SHA256" "$BUNDLE" | sha256sum --check --strict -
  test -d /opt/aura/JAS
  STAGED_FILES=$(ls -A /opt/aura/JAS)
  test -z "$STAGED_FILES"
  tar -xzf "$BUNDLE" -C /opt/aura/JAS --no-same-owner --same-permissions
)
```

Özet kontrolü başarısız olursa **arşivi açma**. Pakette Core kaynakları,
kilitli Python bağımlılık listesi, OCI kurulum dosyaları, örnek ayar, terminal
sohbet istemcisi ve başlatmada kullanılan üç ayrı yerel sağlayıcı betiği bulunur.
Dosya sağlayıcısının gerekli `test-data` dizini boş gelir; örnek dosya taşınmaz. `AURA-OCI-BUNDLE.json` tam commit ve taşınan
dosyaların özetlerini listeler. Model, bağımlılık wheel'leri, gerçek
`.env`, kişisel veri, Git geçmişi, testler ve UI pakette yoktur. Bu bir
çevrimdışı kurulum değil; reçetedeki `uv sync` ve gerçek ARM64 kabul
adımlarının yerini tutmaz. Araç yükleme yapmaz, paket aktarmayı veya
servis kurulumunu başlatmaz.

### Açılan kaynak ağacını kontrol et (salt okunur)

`uv sync` veya root komutlarından **önce**, doğrulayıcıyı ve aynı dizindeki
paketleme modülünü **güvenilen ayrı kopyadan** çalıştır; henüz doğrulamadığın
`/opt/aura/JAS` içinden kod çalıştırma. Beklenen belge özeti ile tam commit
kimliğini arşivi hazırlarken kaydettiğin bağımsız kaynaktan al:

```sh
python3 -B /YOL/GUVENILIR/oci_a1_verify_stage.py \
  --stage-dir /opt/aura/JAS --commit "$COMMIT" \
  --bundle-manifest-sha256 "$EXPECTED_BUNDLE_MANIFEST_SHA256"
```

`a1_source_stage_verified` yalnızca açılan kaynak ağacının doğrulandığı
anlamına gelir. Komut dosya içeriklerini, izinlerini ve boş çalışma dizinini
kontrol eder; fazla dosyayı veya bağlantıyı kabul etmez. Bağımlılık kurmaz,
ağa çıkmaz, servisi değiştirmez ve ARM64/systemd kurulumunu doğrulamaz.
Kontrol sırasında başka süreçlerin bu dizine yazmadığından emin ol;
doğrulamadan sonra içeriği değiştirme. `.venv` oluşturduktan sonra bu
kaynak-kontrol komutunu aynı dizinde yeniden çalıştırma.

### Kaynak ön kontrolü (salt okunur)

Onayladığın ARM64 sunucuda, servis kurulumundan önce sürümün bulunduğu
dosya sistemini ve veri dizininin bağlanacağı dosya sistemini denetle:

```sh
python3 /opt/aura/JAS/core/deployment/oci/oci_a1_host.py \
  --release-dir /opt/aura/JAS --state-dir /var/lib
```

Ayrı bir veri diski kullanacaksan onu bağladıktan sonra gerçek dizini
`--state-dir` olarak ver; araç yoksa başka bir dosya sistemini onun yerine
kullanmaz. Çıkış kodu 0 (`host_profile_ready`) yalnızca bu kabuk için ölçülen
önkoşulların karşılandığını gösterir. Kod 1 ile `blockers` listesi hangi
ölçümün yetersiz kaldığını veya doğrulanamadığını bildirir. Araç dosya
oluşturmaz, ağ isteği yapmaz ve yönetici izni istemez.

Kodu yorumlamak yerine Türkçe çözüm adımlarını almak ve bu komutun
çalıştığı kabuğun Python/UTF-8 ayarlarını da denetlemek için:

```sh
python3.13 -B /opt/aura/JAS/core/deployment/oci/oci_a1_host.py \
  --release-dir /opt/aura/JAS --state-dir /var/lib \
  --check-shell --format text
```

Makinece okunabilir JSON varsayılan kalır. İsteğe bağlı kabuk denetimi
64 bit CPython 3.13 ile dosya sistemi, standart giriş ve çıkışta UTF-8
bekler; örneğin yanlışlıkla seçilen ASCII yerelini bildirir. Bu, servis
kullanıcısı, kurulu sanal ortam veya Türkçe ses kalitesi testi değildir.

Ön kontrol en az 2 CPU kapasitesi (işlemci yakınlığı ve görünür cgroup v2
kotalarının daha dar olanı), işletim sistemi payı sonrası en az 10 GiB
kullanılabilir toplam RAM ve her belirtilen dosya sisteminde varsayılan 15 GiB
boş alan arar. Disk alt sınırı `--min-free-gib` ile değiştirilebilir; model ve
yedek boyutuna göre ayrıca planla. 2 GiB altındaki anlık bellek payı uyarıdır.
İki dizin aynı dosya sistemindeyse boş alanları toplama. Rapor bunu
`release_and_state_share_filesystem` alanında gösterir. Salt okunur bir
dosya sistemi ön kontrolden geçmez; bu kontrol yazma izni veya kullanıcı
kotasını doğrulamaz.

Sürüm ve veri için **ayrı ayrı** alan ayırmayı planlıyorsan, örneğin
hazırlık/bağımlılıklar için 20 GiB ve veri için 30 GiB, iki bütçeyi birlikte
ver:

```sh
python3 /opt/aura/JAS/core/deployment/oci/oci_a1_host.py \
  --release-dir /opt/aura/JAS --state-dir /var/lib \
  --release-budget-gib 20 --state-budget-gib 30
```

Aynı dosya sisteminde bu örnek 50 GiB boş alan ister
(`shared_filesystem_low_free` yetersiz alanı bildirir); farklı dosya
sistemlerindeyse her biri yalnız kendi bütçesiyle karşılaştırılır.
Bu iki seçenek `--min-free-gib` ile birlikte kullanılmaz. Veriyi farklı
bir dosya sisteminde tutmayı planlıyorsan ek olarak
`--require-separate-state-filesystem` ver. Hedef dizin oluşmuş ama veri
dosya sistemi henüz bağlanmamışsa araç aynı dosya sistemine sessizce
devam etmez (`state_filesystem_not_separate`). Bu seçenek belirli bir OCI
diskinin kimliğini doğrulamaz; doğru diskin doğru yere bağlandığını ayrıca
kontrol et. Model, yedek ve büyüme için kendi bütçeni kullan.

Bu kontrol Oracle hesabının Always Free kotasını, gerçek kurulum veya Ollama
performansını doğrulamaz. Çalıştığı kabuğun cgroup sınırını ölçer, bir systemd
servisinin sınırını değil. Core biriminin kendi 8 GiB bellek üst sınırı bu
sonuçtan bağımsızdır; 3. bölümde Core ve Ollama'yı ayrı ölç.

### Sanal ortamı doğrula (salt okunur)

Hazırlık ağacını doğruladıktan ve `uv sync --frozen --no-dev --python 3.13`
başarıyla bittikten sonra, servisi kurmadan önce **ayrıcalıksız** kurulum
hesabıyla çalıştır. Daha önce doğruladığın kaynak kodun dışından bir
doğrulayıcı çalıştırma. `-I -S -B` bu komutun kullanıcı ayarlarını,
sanal ortamın giriş betiklerini ve önbellek yazımını devre dışı bırakır:

```sh
/opt/aura/JAS/core/.venv/bin/python -I -S -B \
  /opt/aura/JAS/core/deployment/oci/oci_a1_verify_runtime.py \
  --release-dir /opt/aura/JAS
```

`a1_runtime_metadata_verified` yalnızca Linux ARM64 üzerindeki bu Python
3.13 ortamında zorunlu paketlerin kayıtlı sürümleri ve düzenlenebilir
AURA Core kaynağı eşleştiğinde çıkar. Eksik/sürümü farklı paketler ayrı
listelenir. İsteğe bağlı ve platforma özgü transitif paketlerin tamamını
denetlemez; paket dosyalarının kurulu olması ya da içe aktarılabilmesi
garantisi değildir. Hiçbir paketi yüklemez, modeli veya servisi başlatmaz,
ağa çıkmaz. 3. bölümdeki gerçek çalışma testini ayrıca uygula.

## 2. Loopback servis kurulumu

AURA'nın gerçek giriş noktası `python -m aura_core` ağ dinlemesini loopback ile sınırlar. Bu korumayı kaldırma; ilk erişim yönetim makinesinden SSH tüneli üzerinden olmalı.

Sürümü ve sabit Python ortamını, Python ortamındaki gerçek interpreter ve
editable paket yolları geçerli kalacak şekilde, sabit `/opt/aura/JAS` yolunda
hazırla. Gerekirse bu boş dizini önce ayrıcalıksız kurulum hesabına geçici
olarak ver, bağımlılık kurulumunu **sabit yolda** yap, ardından tüm sürümü
root sahipli ve grup/diğerleri yazamaz hale getir. Bu adımı mevcut bir
kurulumun üzerinde yapma. Kurulum betiği Git veya uv'yi root olarak
çalıştırmaz ve Ollama kurmaz.

```sh
bash /opt/aura/JAS/core/deployment/oci/aura-a1-install.sh --check
sudo bash /opt/aura/JAS/core/deployment/oci/aura-a1-install.sh --install
sudoedit /etc/aura/core-a1.env
```

`--check` salt okunur; `--install` mevcut servis, ayar ve önceki servis
verisinin üzerine yazmaz. Yeni ayar 0600 izinli ve rastgele üretilen
`AURA_API_BEARER_TOKEN` içerir. Anahtarı terminal kaydına, Git'e veya
tarayıcı koduna koyma. Model adını ve iki Ollama URL'sini doğrula. Betik
servisi başlatmaz; aşağıdaki adım ayrı ve bilinçli bir karardır. Altyapı
paketlerinin kurulumu ve OCI hesabında kaynak açma hâlâ ayrı adımlardır.

Model ayarını tamamladıktan sonra, servisi açmadan kurulu dosya ve yüklenen
systemd birimini karşılaştır:

```sh
sudo python3 /opt/aura/JAS/core/deployment/oci/oci_a1_verify_install.py
```

`installation_verified` çıktısı, kurulu birimin hazırlanan dosyayla aynı
olduğunu, ayar dosyasının root sahipli ve 0600 izinli kaldığını, yüklenen
birimde ek override olmadığını ve beklenen systemd korumaları ile bellek
sınırlarının geçerli olduğunu gösterir. Ayar dosyasının içeriği veya erişim
anahtarı okunmaz. Araç hiçbir dosyayı değiştirmez ve servisi başlatmaz.
`blocked` durumunda `blockers` nedenlerini incele; isteyerek eklediğin bir
systemd override da bu değişikliksiz profil kontrolünde reddedilir. Bu sonuç
model ayarlarının doğruluğunu veya çalışan Core'u tek başına kanıtlamaz.

```sh
sudo systemctl enable --now aura-core-a1.service
systemctl is-active aura-core-a1.service
journalctl -u aura-core-a1.service -n 40 --no-pager
/opt/aura/JAS/core/.venv/bin/python /opt/aura/JAS/core/deployment/oci/oci_core_probe.py live
/opt/aura/JAS/core/.venv/bin/python /opt/aura/JAS/core/deployment/oci/oci_core_probe.py ready
```

Port ilk ayardan farklıysa probe için de `AURA_CORE_PORT` kullan. `live` Core'un HTTP yanıtını, `ready` mevcut Core'un Ollama hazır olma denetimini gösterir. İkisi de gerçek bir uçtan uca Türkçe yanıtın yerine geçmez.

Soğuk açılışta Core ve Ollama'nın hazır olmasını elle tekrar sorgulamak
yerine şu komutla bekle:

```sh
python3 core/deployment/oci/oci_core_probe.py wait-ready --timeout 60
```

Araç yalnızca yerel sağlık uçlarını sorgular, anahtar istemez ve sohbet
başlatmaz. Çıktıda son aşama (`live` veya `ready`), tur sayısı ve geçen süre
yer alır. Hazırsa çıkış kodu 0; süre dolarsa 1 döner. Bekleme süresi,
her ağ okumasının kendi bağlantı süresinden ayrı bir kontrol hedefidir.
Başarı, aşağıdaki kimlik doğrulamalı sohbet kabulünün yerine geçmez.

OCI ve işletim sistemi güvenlik kurallarında 8000, 11434 veya depolama portlarını internete açma. İstemciden bağlantı örneği (SSH hesabı ve sunucu adını değiştir):

```sh
ssh -N -L 18000:127.0.0.1:8000 OWNER@OCI_HOST
curl --fail http://127.0.0.1:18000/api/health/live
curl --fail http://127.0.0.1:18000/api/health/ready
```

Yönetim anahtarı kullanmadan yerel metin sohbetini denemek için [ayrı sohbet istemcisi kılavuzuna](../../../docs/22_IMPLEMENTATION/AURA_CIHAZ_ERISIMI.md#yerel-terminalden-deneme) bak. Bu, fiziksel cihaz oturumu değildir.

## 3. A1 üzerinde gerçek kabul

1. Yeniden başlatma sonrası iki kontrol çalışsın. `ss -lnt` Core'un yalnızca loopback dinlediğini göstersin.
2. Kurulumun sahibine ait istemciden, tercihen yukarıdaki SSH tüneli üzerinden, aşağıdaki komutu bir kez çalıştır. Sabit Türkçe bir kontrol sorusunu yetkili akış ucuna gönderir. İlk görünen metne ve normal bitiş olayına kadar geçen süreyi milisaniye olarak raporlar. Hazır olmayan, boş, eksik veya kesilen yanıt başarılı sayılmaz.
   ```sh
   AURA_CORE_PORT=18000 python3 core/deployment/oci/oci_core_probe.py accept --timeout 120
   ```
   Sunucuda doğrudan çalıştırırsan tünel portu yerine Core'un yerel portunu kullan. Anahtarı görünmeden isteyen terminalde gir; komut satırına düz metin olarak yazma. Araç yönlendirmeleri ve sistem HTTP vekil ayarlarını kullanmaz. Çıktıda anahtar, yanıt metni veya hata gövdesi yoktur. Normal tamamlanma mesajın dil kalitesini doğrulamaz; doğal Türkçe kalite, fiziksel mikrofon ve diğer cihazlar ayrı kabul edilir. Sunucuda sohbet hafızası özellikle açılmışsa sabit deneme sorusu normal sohbet gibi kaydedilebilir.
3. Boşta ve en az üç gerçek istek boyunca `systemctl show aura-core-a1 -p MemoryCurrent -p MemoryPeak` ve `free -h` ile hem Core hem sunucunun belleğini kaydet. OOM veya tekrar başlatma olmamalı; Ollama modelini aynı makinede çalıştırıyorsan ayrıca izle. Bir saniyelik hedef bu ölçüm olmadan doğrulanmaz.
4. İlk kurulum yerel SQLite ile izole. Mevcut PostgreSQL/S3 verisini taşımaz ve boş depoyu eski verinin yerine koymaz. Çok cihazlı üretim, TLS korumalı istemci geçidi, kalıcı yedekleme ve PostgreSQL/S3 geçişi ayrı kabul adımlarıdır.
5. Sorun çıkarsa `sudo systemctl disable --now aura-core-a1.service` ile yalnızca bu servisi durdur. Durum/veri dizinini silme; eski kurulum veya servis olduğu gibi kalır.

## 4. Yerel SQLite yedeği ve geri yükleme provası

Bu araç varsayılan yerel profilin altı bilinen SQLite yolunu kapsar; bulunmayan
dosyaları atlar. Dosya başına tutarlı SQLite yedeği üretir ve WAL'a yazılmış
işlenmiş kayıtları da alır. Ayrı dosyalar arasında tek bir işlem garantisi
olmadığından geniş kapsamlı bir yedekten önce servisi durdur. Özel veritabanı
yolları, yüklenen dosyalar, servis anahtarı, modeller, PostgreSQL, MinIO ve
işletim sistemi imajı bu yedeğe dahil değil.

Yalnızca sahibinin eriştiği diskte gerçek bir hedef oluştur. İlk yedek dizini
önceden var olmamalı. Yedek kişisel veri içerebilir; Git'e veya harici bir
hizmete yükleme.

```sh
sudo install -d -o aura-core -g aura-core -m 0700 /var/backups/aura-core
sudo systemctl stop aura-core-a1.service
sudo -u aura-core /opt/aura/JAS/core/.venv/bin/python \
  /opt/aura/JAS/core/deployment/oci/oci_a1_state.py backup-sqlite \
  /var/lib/aura-core /var/backups/aura-core/a1-ilk-yedek
sudo systemctl start aura-core-a1.service
sudo -u aura-core /opt/aura/JAS/core/.venv/bin/python \
  /opt/aura/JAS/core/deployment/oci/oci_a1_state.py rehearse-sqlite \
  /var/backups/aura-core/a1-ilk-yedek /var/backups/aura-core
```

`rehearse-sqlite` yalnız kapanmış, yan dosyasız, varsayılan profile ait
yedekleri ve kullanıcıya ait 0700 izinli bir geçici üst dizini kabul eder.
Kaynak dosyaları salt okunur açar; yeni bir özel geçici dizine kopyalar,
iki tarafta SQLite bütünlüğünü ve sayfaları karşılaştırır, orijinal
dosyaların baytlarının değişmediğini doğrular ve geçici kopyayı kaldırır.
SQLite'ın kopya başlığında değiştirdiği sayaçlar karşılaştırmanın dışındadır.
Kişisel satır, SQL veya veri özeti göstermez. Prova toplam 512 MiB'a kadar
normal SQLite tablolarına sahip yedekleri destekler. Prova sırasında
yedek dosyalarını başka bir süreç değiştirmemeli.

`sqlite_restore_rehearsed` yalnızca bu kapalı yedekten kopyanın geri
oluşturulduğunu gösterir; çalışan servisin veya çoklu dosya işleminin
doğrulandığı anlamına gelmez. Kalıcı bir inceleme kopyasına özellikle
ihtiyaç varsa `restore-sqlite YEDEK YENI_DIZIN` ayrı bir komuttur ve mevcut
hedefi değiştirmez. Gerçek geri yükleme için servisi durdurup çalışma
durumunu sakla; doğrulanmış dosyaların canlı dizine kontrollü geçirilmesi ve
servisin yeniden test edilmesi ayrı işletim kararıdır.

### Aktarılan yedeğin doğru kopya olduğunu doğrula

Yeni kapalı yedekte, sahibi olduğun makinede ve aktarmadan **önce** ayrı
bir kimlik kontrolü al. Komut dosyaları değiştirmez ve tek bir birleşik
`snapshot_fingerprint` değeri verir; yedek satırı, SQL veya dosya başına
özet göstermez. Bu değeri yedekten ayrı, güvenilen **özel** bir kayda al;
başka bir kaynaktan gelen yedek için aynı makinede yeniden üretilen
özet tek başına kökeni kanıtlamaz. Bu bir imza veya şifreleme değildir.

```sh
sudo -u aura-core /opt/aura/JAS/core/.venv/bin/python \
  /opt/aura/JAS/core/deployment/oci/oci_a1_state.py fingerprint-sqlite \
  /var/backups/aura-core/a1-ilk-yedek
EXPECTED_FINGERPRINT='sha256:BURAYA_AYRI_KAYITTAKI_64_BASAMAK'
sudo -u aura-core /opt/aura/JAS/core/.venv/bin/python \
  /opt/aura/JAS/core/deployment/oci/oci_a1_state.py rehearse-sqlite \
  /var/backups/aura-core/a1-ilk-yedek /var/backups/aura-core \
  --expected-fingerprint "$EXPECTED_FINGERPRINT"
```

Baytlar veya dosya envanteri farklıysa prova dizini oluşturulmadan
işlem durur; başka bir sağlam SQLite yedeği de bu kontrolden geçmez.
Özellikle kalıcı inceleme kopyası oluşturulacaksa `restore-sqlite` da
aynı seçeneği kabul eder. Bu kontrol canlı dizine yazma izni vermez.

Kaynak: [Oracle Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm).

### Ayrı statik web paketi (yayın veya eşleşme değil)

Oracle Core kaynak paketinin yanında, **aynı Git commit'inden** tarayıcı arayüzü ZIP'i
üretilebilir. Bu paket sadece mevcut Türkçe Vite arayüzünü, kurulum bildirimini,
simgeleri ve statik varlıkları içerir. Birleşik ürünün arayüz bileşenidir; Core
kurucusu bunu yayınlamaz ve bu aşamada hesaba, mikrofona, kameraya veya Core'a bağlamaz.

Derleme makinesinde Git, Python 3.13 ve Node.js 24 gerekir. npm, depodaki
`package-lock.json` ile kurulum yapar; Electron kurulum betikleri çalıştırılmaz.
Tekrarlanabilirlik aynı commit, Node/npm sürümleri ve derleme platformu içindir.
Yerel düzenlemeler, ortam dosyaları ve Owner anahtarı derlemeye alınmaz.

```bash
commit="$(git rev-parse HEAD)"
python3.13 core/deployment/oci/oci_a1_web_bundle.py build \
  --repo . --commit "$commit" --output /tmp/aura-web.zip
python3.13 core/deployment/oci/oci_a1_web_bundle.py verify \
  --bundle /tmp/aura-web.zip
python3.13 core/deployment/oci/oci_a1_web_bundle.py preview \
  --bundle /tmp/aura-web.zip --port 5280
```

Makinedeki tarayıcıda `http://127.0.0.1:5280/` adresini açın. Önizleme sadece
ZIP'in doğrulanmış statik dosyalarını sunar, önbelleğe aldırmaz ve hiçbir API'yi
aktarmadan çalışır. Telefon görünümü tarayıcının cihaz görünümüyle sınanabilir;
bu gerçek telefon eşleşmesi veya TLS doğrulaması değildir. Uzak cihaz erişimi için
Vite'ın geliştirme/önizleme proxy'sini veya Core'un Owner API'sini internete açmayın.
Kaynağı doğrulanmış ZIP için derlemenin verdiği dış SHA-256 değerini kullanın;
ZIP içi dosya özeti tek başına yayıncı kimliğini doğrulamaz.
