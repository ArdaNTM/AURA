# AURA Central · Frankfurt Always Free · Resource Manager

**Bu ZIP ile ilk adım yalnızca Plan.** Stack bir A1 VM ve toplam 100 GB iki disk
tanımlar. AURA uygulamasını kurmaz, GPU kiralamaz, Oracle'a giriş yapmaz, bütçe
ya da promosyon kredisi kullanımı başlatmaz. Ubuntu ilk önyükleme yapana kadar
ARM64 donanım ve hizmet kabulü yoktur.

## 1. Ücret ve kota ön kontrolü

1. Oracle Console'da **tenancy home region** gerçekten **Germany Central
   (Frankfurt), eu-frankfurt-1** olmalı. Yalnız bölge seçicisinde Frankfurt
   görünmesi yeterli değil. Farklıysa **Apply yapma**.
2. Frankfurt'taki tüm compartment'larda mevcut A1 kullanımını, boot ve block
   disklerini (ayrılmış ve durmuş VM'lere ait diskler dahil) ve ücretli SKU'ları
   kontrol et. [Oracle Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
   güncel olarak 1.500 A1 OCPU-saat ve 9.000 GB-saat/ay, ana bölgede 200 GB
   toplam disk ve toplam beş disk yedeği listeliyor. 31 günlük ayda bu VM
   1.488 OCPU-saat ve 8.928 GB-saat kullanır. Dolayısıyla başka A1 yükü aynı
   kotaya sığmayabilir. Kurulum 50 GB boot + 50 GB veri diski kullanır.
   Kalan 100 GB bir Terraform kaynağı değil, GPU işçisi için korunacak paydır.
3. Boot diski **Balanced, 10 VPU/GB**; veri diski **Lower Cost, 0 VPU/GB**. Otomatik performans artışı istenmez;
   bu performansın ve seçilen Ubuntu imajının tenancynin ücretsiz tahmininde
   kaldığını Console'da kontrol et. İmaj Oracle'ın
   [resmî Frankfurt Canonical Ubuntu 24.04 ARM64 kaydıdır](https://docs.oracle.com/en-us/iaas/images/ubuntu-2404/canonical-ubuntu-24-04-aarch64-2026-09-18-0.htm).
   İşletim sistemi / marketplace aboneliği veya özel imaj depolama ücreti ekleme.
4. Paket NAT/LB, GPU, ücretli veritabanı, özel KMS anahtarı veya yedekleme
   politikası oluşturmaz. Geçici public IPv4 adresi, ağ çıkışı ve varsa seçtiğin
   DNS, TLS veya harici yedek hizmetlerinin ücretini ayrıca kontrol et.
   Oracle'a göre [aylık ilk 10 TB internet çıkışı ücretsizdir](https://www.oracle.com/cloud/networking/pricing/);
   eşik tüm kullanım için paylaşılır. PAYG'de aşım ücretlenebilir; bütçe
   uyarısı sert bir durdurma sınırı değildir. A1 kapasite yetersizliğinde
   ücretli şekle veya başka bölgeye otomatik geçiş yoktur.
5. [Oracle'ın boşta kalan Always Free VM'leri geri alma koşulları](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
   nedeniyle sürekli kullanılabilirlik garantisi yok. Kurtarma için şifreli
   bir kopyayı ayrı yerde sakla. Ocak 12 promosyon bitişi ücretsiz kotayla aynı
   şey değil; bu planı doğrulamak için promosyona güvenme.

### Salt okunur tenancy ön kontrolü (Owner)

Önceden yapılandırılmış, kapsamı salt okuma olan OCI CLI profiliyle:

```bash
python3 tenancy_preflight.py --profile "$READ_ONLY_PROFILE" \
  --tenancy-ocid "$TENANCY_OCID" --compartment-ocid "$COMPARTMENT_OCID" \
  --availability-domain "$AVAILABILITY_DOMAIN"
```

Araç Frankfurt ana bölgesini, tenancy kökü ve alt compartment'larındaki A1
ve boot/block diskleri, seçili AD'de servis kotasını ve tenant genelinde
tamamlanmış UTC günlerinin toplu maliyetini okur. OCI Usage API sorgusunun
salt okunur sonucu fatura veya rezervasyon değildir. Özel kullanıcı verisi,
anahtarlar, kaynak kimlikleri ve ham billing kayıtları çıktıya yazılmaz.
Çıkış 2 eksik/başarısız okuma, 3 disk/A1 kotası/kanıt incelemesi gerektiği
anlamına gelir. Çıkış 0 bile geçmiş ay içi A1 kullanımı, eksik IAM görüşü,
bölgesel fiziksel kapasite, ağ/yedekleme ücretleri veya promosyon tüketimi
için garanti değildir. Kimlik yetkilendirmesi eksikse Apply yapma.
[OCI kota dokümanı](https://docs.oracle.com/en-us/iaas/Content/General/service-limits/overview.htm)
ve [Cost Analysis](https://docs.oracle.com/en-us/iaas/Content/Billing/Concepts/costanalysisoverview.htm).

## 2. Oracle Resource Manager: Plan, sonra dur

1. Önceden oluşturduğun AURA compartment'ını seç. Frankfurt Console →
   **Developer Services → Resource Manager → Stacks → Create stack**.
   **My configuration / ZIP file** seç; Terraform sürümü **1.5.x** ve pakette kilitli Oracle OCI sağlayıcısı **6.35.0**, çalışma
   klasörü ZIP kökü. ZIP içinde kullanıcı sırrı, özel anahtar veya tfstate yok.
2. `compartment_ocid`, Frankfurt `availability_domain` (tenancy önekli tam
   dize) ve kendi Ed25519 **açık** anahtarını `ssh_authorized_key` olarak
   ver. Ana bölge, kapasite ve ücret kontrolünün ardından
   `acknowledge_free_capacity=true` yap. Her iki dış girişin varsayılanı
   kapalıdır. İlk kurulum için SSH açacaksan sadece Owner'ın denetimindeki
   sabit IPv4 /32'yi `ssh_source_cidr` olarak gir. 443'ü, gerçek TLS ve
   güvenli gateway ayrı test edilene kadar açma. Uygulama portları ve veritabanı
   internetten erişilebilir olmamalı.
3. **Plan** çalıştır; **Apply** çalıştırma. İlk iş tam olarak sekiz kaynağı
   eklemeli; değiştirme/silme, ikinci VM, ek disk, GPU, geniş SSH veya ek
   güvenlik listesi olmamalı. Plan maliyet faturası veya gerçek kapasite
   rezervasyonu değildir.
4. İsteğe bağlı: Yetkili, zaten yapılandırılmış OCI CLI hesabın varsa
   [Plan JSON çıktısını](https://docs.oracle.com/en-us/iaas/Content/ResourceManager/Tasks/get-job-tf-plan.htm)
   indir ve ZIP'i açtığın dizinde kontrol et. Dosyayı herkese açık paylaşma.

   ```bash
   umask 077
   oci resource-manager job get-job-tf-plan --region eu-frankfurt-1 \
     --job-id "$PLAN_JOB_OCID" --file tfplan.json --tf-plan-format JSON
   # Beklenen değerler Plan'dan okunmaz; bağımsız Owner kayıtlarından gelir.
   SSH_FP="$(ssh-keygen -lf "$OWNER_PUBKEY" -E sha256 | awk 'NR==1 {print $2}')"
   python3 review_plan.py tfplan.json --compartment-ocid "$COMPARTMENT_OCID" \
     --availability-domain "$AVAILABILITY_DOMAIN" --ssh-key-fingerprint "$SSH_FP"
   # Plan SSH açık olarak oluşturulduysa aynı komuta şunu ekle:
   # --ssh-source 203.0.113.42/32  (örnek; kendi onayladığın adresi gir)
   ```

   Bu kontrol ilk kurulum içindir, sonraki değişiklik planlarını onaylamaz.
   JSON, aynı başarıyla bitmiş Plan işinden gelmeli. Checker, bekleyen yeni
   kaynak referanslarında Terraform'un JSON'da yayımladığı bağımlılıkları
   doğrular. Bu, değiştirilmiş bir stack'in kimlik doğrulaması değildir;
   yüklenen ZIP'in doğrulanmış SHA-256 ile eşleşmesini de kontrol et. SSH/443 ile ilgili
   değişiklikler için yeni bir Plan ve Owner incelemesi gerekir.

## 3. Apply sonrası ayrı kabul

- Ubuntu `uname -m` → `aarch64`; `/etc/os-release` → Ubuntu 24.04.
  OCI Console'da iki diskin boyutunu, AD'yi ve attachment kimliğini kontrol et.
  Başka bir disk otomatik formatlanmaz. Onaylı veri diski doğru UUID ile
  bağlanmadan AURA durumu boot diski üzerinde başlatılmamalı.
- İlk erişim ayrı bir Owner SSH anahtarı ile, sabit /32 ve doğrulanmış
  host fingerprint üzerinden. Friday'e Oracle şifresi, private SSH anahtarı
  veya Owner AURA anahtarı verilmez. Gelecekte geliştirici erişimi ayrı,
  iptal edilebilir, süreli anahtarla ve sudo/OCI API erişimi olmadan açılır;
  izinli inceleme ve test komutları ayrı bir işletim hesabında çalışır.
- Core, Ollama ve PostgreSQL loopback/Unix socket sınırında kalır. MCP
  yetkilendirmesi Core üzerinden geçer; TLS gateway yalnız ürünün izinli
  rotalarını sunar. Owner yönetim anahtarları istemcilere verilmez.
- Sunucu kabulü ayrı: gerçek ARM64 paket açılışı, aynı kullanıcıya ait
  ayrı iptal edilebilir cihaz oturumları, ortak hafıza ve kalıcı görev,
  izin verilmeyen rotaların kapalı olması, uçtan uca TLS, test geri yükleme,
  sürüm rollback ve faturalama kontrolü. GPU çalışanı ancak kota **ve ayrı
  açık onaydan** sonra bağlanır. Eğitim verisi ve model dosyaları,
  disk kota kontrolü ve SHA-256 doğrulaması olmadan kopyalanmaz.

**Rollback:** Uygulama sürümünü geri almak ile Terraform kaynağını silmek
aynı değil. Veri diski `prevent_destroy` ile korunur. Stack'i silme veya
Terraform destroy yapma. Ayrı onayla önce hizmetleri durdur, şifreli yedeği
test et, uygulama sürümünü geri al; kaynak değişikliğine ancak yeni Plan
ve onayla geç.

Uygulama adımları: [FRANKFURT-APP.tr.md](FRANKFURT-APP.tr.md). Paketteki
`aura-a1-pg-vault.sh` yalnız bağlı kalıcı diskte çalışır ve şifreli yedekten
ayrı bir prova DB'sine geri yükleme yapar; veri tabanı veya servis kurmaz.

İlk ve geri alınabilir SSH: [ssh/README.tr.md](ssh/README.tr.md).
Owner onaylı ARM64 host denetleyicisi: [FRANKFURT-HOST-CONTROLLER.tr.md](FRANKFURT-HOST-CONTROLLER.tr.md).
Şifreli, sunucudan ayrı yedek adımları: [OFF-INSTANCE-BACKUP.tr.md](OFF-INSTANCE-BACKUP.tr.md).

### Apply öncesi ayrı kontrol: A1 ay içi tüketimi

Bugünkü envanterde görünmeyen, daha önce kapatılmış bir A1 bile bu ay
ücretsiz saat tüketmiş olabilir. Maliyet raporunda sıfır görünmesi tüketimin
sıfır olduğunu göstermez. Oracle, [Cost Analysis verilerinin 48 saate
kadar gecikebileceğini](https://docs.oracle.com/en-us/iaas/Content/Billing/Concepts/costanalysisoverview.htm)
belirtiyor. Güncel hesap koşullarını ayrıca kontrol et; hesap aşağıdaki
ihtiyatlı 1.500 OCPU-saat / 9.000 GB-saat sınırlarını kullanır.

Owner, mevcut salt okunur OCI profili ile başı UTC ayın ilk günü 00.00,
sonu en az 48 saat öncesine düşen son UTC gece yarısı olan şu sorguyu
çalıştırabilir. Tenancy genelinde çalıştır: bölge, compartment veya kaynak
filtresi ekleme. `START`, `END`, `TENANCY`, `PROFILE` ve aşağıdaki
`LAUNCH` değerlerini kendi hesabına göre belirle; bu sorgu kaynak oluşturmaz.

```bash
umask 077
oci usage-api usage-summary request-summarized-usages \
  --profile "$PROFILE" --region eu-frankfurt-1 --tenant-id "$TENANCY" \
  --query-type USAGE_ONLY --granularity DAILY --is-aggregate-by-time true \
  --group-by '["skuPartNumber","unit"]' \
  --filter '{"operator":"OR","dimensions":[{"key":"skuPartNumber","value":"B93297"},{"key":"skuPartNumber","value":"B93298"}]}' \
  --time-usage-started "$START" --time-usage-ended "$END" --limit 10 --output json \
  > a1-usage-private.json
python3 a1_monthly_budget.py a1-usage-private.json \
  --coverage-start "$START" --coverage-end "$END" --launch "$LAUNCH" \
  --other-ocpu-hours-upper-bound "$OTHER_OCPU_HOURS" \
  --other-memory-gb-hours-upper-bound "$OTHER_MEMORY_GB_HOURS"
```

[OCI CLI sorgu referansı](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/usage-api/usage-summary/request-summarized-usages.html).
Üst sınırlar, `END` sonrasındaki **uzlaştırılmamış mevcut/geçmiş kullanım**
artı ay sonuna dek planlanan **diğer** A1 iş yükleri içindir; yeni 2 OCPU /
12 GB AURA sunucusunu burada tekrar sayma. Bu aralıkta başka A1 tüketimi
olmadığını Owner bağımsız olarak doğrulamadan sıfır yazma. Araç, tarihlerin
ve iki sayaç biriminin eşleşmesini arar; eksik veya farklı biçimli çıktı
sıfır sayılmaz. Böyle bir durumda faturayı/kullanım ekranını ve hesabın
kotasını elle kontrol et. İlk günlerde yeterli bir pencere bulunmadığında
araç otomatik olumlu sonuç vermez. Çıktıda yalnız toplamlar bulunur; ham
dışa aktarımı paylaşma.

Bu, yalnız A1 tüketimi için çevrimdışı bir senaryo hesabıdır. Disk/VPU,
yedek, trafik, genel IP, diğer hizmetler, kapasite ve sözleşme koşulları
ayrı kontrol edilir. Başlatma tarihi değişir veya ay dönerse yeniden
hesapla; başarılı sonuç **Apply yetkisi değildir**.
