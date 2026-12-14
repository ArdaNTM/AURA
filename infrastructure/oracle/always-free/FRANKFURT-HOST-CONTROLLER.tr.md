# Owner kontrollü ARM64 sunucu işletimi

Bu araç Oracle'da çalıştırılmadı. Terraform Apply yapmaz; yalnız ayrı onaydan
sonra Owner'ın bizzat yöneteceği mevcut Ubuntu 24.04 ARM64 sunucusunda kullanılır.
`UUID`, konsolda doğru OCID'ye bağlanan ve `/dev/oracleoci/oraclevdb` olarak
görünen **mevcut dosya sisteminin** UUID'sidir. Boş, bölümlenmiş,
başka yere bağlı veya kimliği belirsiz aygıtta durur. Aracı bağımsız doğruladığınız `/opt/aura/JAS/core/deployment/oci/oci_a1_install_pair.py` yanına yerleştirin. Boş diski hazırlamak
ayrı bir Owner işlemi; bu araç hiçbir durumda formatlamaz.

1. Yönetici olarak boş, bağlantısız `/var/lib/aura` dizinini oluşturun.
   `sudo bash aura-a1-host-controller.sh mount "$UUID" --owner-approve-mount`
   yalnız yeni `var-lib-aura.mount` yazar ve başlatır. Mevcut fstab/birim
   korunur. Başarısızlıkta veriyi silmez ve mevcut aygıtı sökmez.
2. Ayrı login olmayan `aura-postgres` hizmet hesabı ve ayrı AURA uygulama
   hesabı kullanın. PostgreSQL kümesini yalnız ayrı boş veri dizinine hazırlayın.
   Betik PostgreSQL paketini kurmaz, küme oluşturmaz veya şema yüklemez.
   Standart sistem kümesini değiştirmeyin. Onaylı ayrı hizmet biriminde
   `listen_addresses=127.0.0.1`, özel veri dizini, boot öncesi mount bağımlılığı
   ve Unix soketi kullanın. Owner doğrulaması ve bağımsız SHA sonrasında
   `sudo bash aura-a1-host-controller.sh postgres-start "$UUID" --owner-approve-postgres-start "$PG_UNIT_SHA"`.
   Mevcut root sahipli birim veya doğrulanmış hizmet hesabı yoksa durur.
   Giriş rolleri ve tablolar için A1 uygulama reçetesini kullanın.
3. Ayrı AURA uygulama hesabında güvenilir komutların yanında
   `AURA_PYTHON=/opt/aura/venv/bin/python` ve
   `AURA_RELEASE_PREFIX=/var/lib/aura/product/releases-root` ortamını verin.
   Venv ve onaylı ARM64 Ollama localhost kurulumu önkoşuldur.
   `bash aura-a1-host-controller.sh install "$UUID" --owner-approve-install "$PAKET" "$COMMIT" "$INDEX_SHA"`.
   Sürüm arşivini doğrular; başlatmaz.
4. Mevcut `oci_a1_install_pair.py stage-unit` ile 0700 birim dizininde
   `aura-paired.service` üretin. Ortamı, varsayılan 8000/8443/11434 portlarını
   ve cihaz/TLS/PG ayarlarını inceleyin. `[Service]` bölümünde aşağıdaki
   satırı ekleyin; `UUID_DEGERI` yerine doğrulanmış UUID'yi yazın. Bu komut
   her yeniden başlatmada yanlış/eksik diskte hizmeti durdurur:

   ```ini
   ExecStartPre=/usr/bin/findmnt --noheadings --mountpoint /var/lib/aura --source UUID=UUID_DEGERI
   ```

   Sürümle beraber SHA-256'yı ayrı
   güvenilen kayıtta tutun. Başlatmak için
   `bash aura-a1-host-controller.sh start "$UUID" --owner-approve-start "$UNIT_SHA"`.
   Bu seçenek henüz açılışta kullanıcı servisini kalıcı etkinleştirmez.
5. `bash aura-a1-host-controller.sh health "$UUID"` sabit localhost Core
   uçlarına bakar. A1 reçetesindeki gerçek Türkçe model kabulünü ayrıca
   yürütün. Hazır uç, ses/fiziksel cihaz/kalite kanıtı değildir.
6. Başarıyla `activate-checked` yapılmış iki paket arasında
   `bash aura-a1-host-controller.sh rollback "$UUID" --owner-approve-rollback "$ACTIVE_SHA" "$PREVIOUS_SHA"`.
   Önceki sürümü seçip servisi durdurur; kullanıcı birimi yeni sürüm özetine
   bağlı olduğundan, önceki birim yeniden hazırlanıp doğrulanmadan açmaz.
   PostgreSQL şemasını, dosyaları ve veri diskini değiştirmez. Şema
   uyumu doğrulanmadan canlı veriyle geri dönmeyin.
