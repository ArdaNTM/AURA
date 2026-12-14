# Frankfurt ZIP v3: yarım kalan kurulumdan kurtarma

OCI, `launch_options` verildiğinde ağ türü de istedi. v3'te bu alan
`PARAVIRTUALIZED`; boot ve veri diskinin aktarım şifrelemesi açık kalır.
Altı mevcut kaynağın tanımı ve Terraform adresleri değişmedi.

1. Frankfurt → Resource Manager'da **yarım kalan mevcut stack'i** aç.
   Stack OCID'sini ve Terraform 1.5.x seçimini kontrol et. **Yeni stack
   oluşturma, Apply/Destroy/Rollback çalıştırma.** Bir iş çalışıyorsa bekle.
2. [Mevcut stack state dosyasını](https://docs.oracle.com/en-us/iaas/Content/ResourceManager/Tasks/get-stack-tf-state.htm)
   özel olarak indir. State içindeki beş ağ kaynağı ile
   `oci_core_volume.data` için OCID'leri OCI Console'daki kaynaklarla
   karşılaştır. Veri diskinin 50 GB olduğunu ve VM/attachment/başka boot
   diskinin beklenmedik biçimde oluşmadığını kontrol et. State ve canlı
   envanter uyuşmazsa dur: yeni state yükleme, mevcut adresi silme, diski
   bağlama/formatlama veya yeniden oluşturma. Eksik eşlemelerin nasıl
   uzlaştırılacağı ayrı Owner incelemesi gerektirir.
3. **Aynı stack'te Edit → yeni Terraform ZIP** ile v3'ü yükle. Mevcut
   compartment, AD, SSH anahtarı, SSH izinli IP ve HTTPS değişkenlerini
   olduğu gibi bırak; altyapı değişikliğini sadece ağ türüne sınırla.
   [Oracle: Stack yapılandırmasını güncelleme](https://docs.oracle.com/en-us/iaas/Content/ResourceManager/Tasks/update-stack-tf-config.htm).
4. **Plan** çalıştır. Hedef: **2 add / 0 change / 0 destroy**, yalnız
   `oci_core_instance.aura` ve `oci_core_volume_attachment.data`.
   [Plan JSON'unu](https://docs.oracle.com/en-us/iaas/Content/ResourceManager/Tasks/get-job-tf-plan.htm)
   bu yeni başarılı Plan işinden indir. Plan ve state hassas olabilir;
   özel dizinde tut ve ham içeriklerini paylaşma.
5. Bağımsız doğruladığın compartment, AD ve **public** SSH anahtarının
   `ssh-keygen -lf OWNER.pub -E sha256` çıktısındaki parmak izini kullan:

   ```bash
   python3 review_plan.py tfplan.json --recovery-state existing-stack.tfstate \
     --compartment-ocid "$COMPARTMENT" --availability-domain "$AD" \
     --ssh-key-fingerprint "$FINGERPRINT"
   ```

   Önceki stack değişkenlerinde SSH girişine izin verilmişse aynı değeri
   `--ssh-source 203.0.113.42/32` yerine **gerçek mevcut /32** ile ver.
   Yalnız mevcut Plan'da ayrıca onaylanmış HTTPS varsa `--https` ekle.
   Her beklenmedik kaynak, değişiklik, silme veya state uyuşmazlığında
   **Apply yapma**. Bu araç OCI'ye bağlanmaz ve kendi başına Apply yetkisi
   vermez. Sonraki bir Apply ayrıca onaylanmalı ve o başarılı Plan işine
   bağlı olmalıdır.

## Kaynak ve maliyet sınırı

Bağımsız ikinci veri diski, GPU, yük dengeleyici, NAT veya ücretli servis
eklenmiyor. Daha önce oluşturulan **50 GB veri diski** aynı OCID ile
bağlanacak. VM ilk kez oluşturulurken yanında **planlanan 50 GB açılış
diski** oluşur; bu v2 kapsamındaydı. Paket toplamı 100 GB'dır. Mevcut
stack dışındaki tenancy depolaması, ücretin başlamaması, A1 saat
kotaları ve Frankfurt kapasitesi çevrimdışı Plan kontrolüyle doğrulanamaz.
Owner, kota/maliyet ön kontrolünü ve varsa v3 dışındaki mevcut kaynakları
ayrıca değerlendirmeli.
