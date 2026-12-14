# Frankfurt A1: uygulama hazırlığı, kabul ve geri dönüş

Bu adımlar Terraform Plan'dan ayrıdır. Kaynak yöneticisine yükleme, Apply,
disk başlatma veya sunucu kurulumu yapmazlar. Aşağıdaki işlemleri yalnız
Owner, ayrıca onaylanmış A1 sunucusunda yapmalıdır.

1. Terraform çıktısındaki kalıcı aygıtı OCI Konsolu ve `lsblk -o NAME,SIZE,FSTYPE,UUID,MOUNTPOINTS`
   ile eşleştir. Dolu aygıtı yeniden biçimlendirme. Owner tarafından seçilen
   mevcut dosya sistemini UUID ile `/var/lib/aura` altına bağla ve
   `mountpoint /var/lib/aura` ile denetle. İşletim sistemi açılış diskiyle
   karıştırma. AURA süreçleri ancak kalıcı disk bağlıysa başlamalı.
   Ayrı 0700 dizinlerde model, veri seti, PostgreSQL, cihaz kaydı ve yedek
   tut; yedek kimliğini ayrı, cihaz kayıt dosyalarını 0600 tut.
2. [Mevcut doğrulanmış aday reçetesi](https://github.com/ArdaNTM/JAS/blob/78ba74d0cdfbae1855e0f0a19c0b740a3be64e84/core/deployment/oci/CANDIDATE.tr.md) ile aynı commit'teki
   Core/Web çiftini üret. Güvenilir ayrı kayıttan commit ve index SHA-256
   değerini al. Onaylı Python 3.13 bağımlılıklarını ve ARM64 yerel Ollama'yı
   kur; Ollama'yı yalnız `127.0.0.1:11434` üzerinde dinlet. Sırf plan için
   model indirme veya paket kurma. Mevcut Core systemd kurulumu ile birleşik
   launcher'ı aynı 8000 portunda aynı anda başlatma.
3. Mevcut cihaz geçidinin PostgreSQL seçeneği localhost TCP kullanır.
   PostgreSQL'i internetten erişilemez kıl. Cihaz işleri ve açıkça kaydedilen
   sohbet parçaları için ayrı, nesne oluşturamayan rollere yalnız gereken
   tablolar ve şema erişimini ver. Uygulama konfigürasyonlarını düzenleyen
   Owner, iki ayrı 0600 dosyada mevcut sürümün
   `{version,port,database,user,password}` şemasını kullanmalı. Kurulu
   sürüm için tablo sözleşmesini `scripts/https_chat/gateway.py` içindeki
   `PostgresTasks` ve `PostgresClips` sınıflarından doğrula.
   Bu depolar Core'un otomatik hafızası değildir; launcher Core'un otomatik
   sohbet hafızasını ve harici MCP sağlayıcıları bu profilde kapalı tutar.
4. Yönetilen uygulama sürümünü kalıcı diskte özel bir kurulum dizinine al.
   `$PREFIX` örneği `/var/lib/aura/releases/aura`; üst dizin yalnız ayrı
   AURA işletim hesabına ait 0700 bir dizin olmalı. Çalışan sistemi değiştirmeden
   mevcut sürüm seçeceği için, var olan Prefix'e `install` yerine `add` kullan.

   ```bash
   mountpoint -q /var/lib/aura &&
     python3.13 -IB /opt/aura/JAS/core/deployment/oci/oci_a1_install_pair.py install \
       --prefix "$PREFIX" --directory "$ADAY" --commit "$COMMIT" --index-sha256 "$INDEX_SHA256"
   ```

   Birleşik, Türkçe canlı model kabulü için mevcut gerçek giriş noktası:

   ```bash
   mountpoint -q /var/lib/aura &&
     python3.13 -IB /opt/aura/JAS/core/deployment/oci/oci_a1_launch_pair.py \
       --directory "$ADAY" --commit "$COMMIT" --index-sha256 "$INDEX_SHA256" \
       --cert "$TLS_CERT" --tls-key "$TLS_KEY" --trust-ca "$TLS_CA" \
       --devices "$DEVICE_REGISTRY" --model qwen3:4b-instruct-2507-q4_K_M \
       --tasks-postgres-config "$PG_TASKS" --saved-chat-postgres-config "$PG_CLIPS" \
       --timeout 120 --check --accept-device-key-file "$TEST_DEVICE_KEY" --require-turkish-answer
   ```

   Başarı yalnız o paket, sertifika, kimlik ve gerçek modelle sınanan akışı
   kapsar. `--check` avantajı işi bitirince iki süreci kapatmasıdır; canlı
   servis başlatmaz. Sonra mimariyi `uname -m`, sınırları `ss -lnt`,
   yeniden başlatma ve disk durumunu `findmnt /var/lib/aura` ile doğrula.
5. Varsayılan cihaz geçidi loopback'tir. Var olan opt-in özel IPv4 profili,
   sertifikada o IP'nin SAN alanını ve CIDR olarak RFC1918 /24 veya daha dar
   ağ ister. Yalnız ayrıca onaylanmış özel ağ ve istemci erişimiyle
   `--private-ip` ve `--private-network` kullan. Genel yük dengeleyici,
   ters vekil veya genel PostgreSQL kuralı ekleme. Owner anahtarı cihazlara
   verilmez; her cihaz ayrı, süreli, iptal edilebilir oturum kullanır.
   Fiziksel iPhone/iPad/PC kabulünün ve özel ağ yapılandırmasının yerini
   bu komutlar tutmaz.
6. Model Factory'nin A10 profilleri ve GPU worker kurulumu ayrıdır. A1 CPU
   makinesinde eğitim başlatma. Dosyaları hash ile doğrula; A10 kotası,
   worker kimliği, teslimat politikası ve maliyet onaylanana kadar aktif
   worker başlatma.

## Şifreli PostgreSQL yedeği (Owner)

`age` ve sunucuyla uyumlu PostgreSQL istemci araçları yetkili olarak
kurulduğunda, PostgreSQL erişimi olan ayrı işletim hesabının sahip olduğu
0700 `/var/lib/aura/backup-pg` dizinini hazırlayın. Betik root'u reddeder
ve yalnız yerel Unix soketini kullanır. Kaynağa yedek rolünün okunması
gereken her tabloya erişimi olmalıdır; tablo veya veritabanı bazlı
yetkilendirmeyi aşmak için root kullanmayın. Prova veritabanı yaratma hakkı
ayrı izole prova hesabına/PG kümesine verilebilir. Üretim sürecine bu
hakkı vermeyin.

```bash
bash aura-a1-pg-vault.sh backup aura_device kabul-01 "$AGE_RECIPIENT"
bash aura-a1-pg-vault.sh rehearse aura_restore_kabul01 kabul-01 "$AGE_IDENTITY_FILE" "$BAGIMSIZ_SHA256"
```

SHA-256'yı ayrı güvenilen kayıtta saklayın. Yalnız kendi güvenilir
yedeklerinizi açın. Prova önce şifreli veri ve SHA-256 denetimini yapar;
eski veritabanına yazmaz veya onu silmez. Üretime taşıma ayrı onay ister.
Aynı disk içindeki şifreli yedek, disk kaybına karşı tek başına yeterli
değildir. Ayrı şifreli kopya hedefi ve kota onaylanmadan ağ yüklemesi ya
da OCI yedek servisi açılmaz. Cihaz verisinin DB yedeği anahtar listelerini,
Core'un kapalı/ayrı belleğini ve modelleri içermez.

## Sürüm geri dönüşü

Yeni ve önceki sürüm çiftlerini ayrı doğrula; önceki commit ve dış özetini
koru. Adayı canlı portlar yerine ayrılmış prova portlarıyla ve ayrı test
verisiyle doğrula. Başarısız sürümde yalnız o süreci durdur; önceki doğrulanmış
çifti aynı onaylı ayarlarla yeniden seçip Türkçe kabulü tekrar çalıştır.
Veri şeması değişmişse önceki uygulamayı üretim verisine bağlama: önce izole
geri yükleme, ayrı Owner onayı ve veri uyumluluğu kontrolü gerekir.
Terraform Destroy veya bulut disk silme uygulama geri dönüşü değildir.

Onaylı geri dönüşte seçimi atomik olarak değiştiren mevcut araç:

```bash
mountpoint -q /var/lib/aura &&
  python3.13 -IB /opt/aura/JAS/core/deployment/oci/oci_a1_install_pair.py rollback \
    --prefix "$PREFIX" --expect-active "$YENI_INDEX_SHA256" --expect-previous "$ESKI_INDEX_SHA256"
```

Bundan sonra onaylı eski sürümle `start --prefix "$PREFIX"
--index-sha256 "$ESKI_INDEX_SHA256"` ve yukarıdaki TLS, model ve PostgreSQL
argümanlarını kullan. Açılış kontrolü için aynı komuta `--check`, yalnız
kabul cihazının anahtar dosyası ve `--require-turkish-answer` eklenir.
Sürekli hizmete geçmeden önce mevcut `stage-unit` ile üretilen servise
`ExecStartPre=/usr/bin/mountpoint -q /var/lib/aura` kontrolünü ekle ve
ayrı işletim hesabında doğrula. Canlı sağlık izlemesi ve cihazlara açma
bu adaya dahil olan bir kabul sonucu değildir.
