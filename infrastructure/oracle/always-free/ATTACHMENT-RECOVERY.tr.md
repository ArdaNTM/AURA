# Frankfurt v4 · kalan şifreli disk bağlantısı

**Yalnız teşhis ve Plan. Üçüncü bir Apply denemesi yapma.** Mevcut A1,
açılış diski, ayrı 50 GB veri diski ve ağ kaynaklarına dokunma. Bu ZIP,
OCI'nin önceki 400 yanıtını düzelttiğini varsaymaz. Doğrulama yokken
bağlantı önkoşulu varsayılan olarak kapalıdır.

## 1. Owner salt okunur kontrolü

Mevcut Resource Manager stack'inden güncel state'i indir. Yedi adres ve
kimlik mevcut kaynaklarla aynı olmalı. Var olan A1 ve veri diskinin
OCID'lerini Console'dan bağımsız doğrula. Onaylı salt okunur OCI CLI
profilinde:

```bash
python3 attachment_preflight.py --profile "$PROFILE" \
  --instance-ocid "$INSTANCE" --volume-ocid "$VOLUME" \
  --compartment-ocid "$COMPARTMENT" --availability-domain "$AD"
```

Araç yalnız Oracle okumaları yapar: imaj/A1 eşleşmesi, PV ağ ve disk
modları, şifreleme göstergeleri, aynı AD'de mevcut iki 50 GB disk,
önceden bağlı olmayan veri diski ve boş aygıt yolu. JSON çıktısında
OCID, anahtar veya ham API içeriği yoktur. Bir alan yoksa veya olumsuzsa
uyumluluğu varsayma. **Tümü olumlu olsa bile önceki API reddini
geçersiz kılmaz.**

## 2. OCI’nin doğrulayacağı ayrım

İmaj: `Canonical-Ubuntu-24.04-aarch64-2026.09.18-0`, Frankfurt'ta
`ocid1.image.oc1.eu-frankfurt-1.aaaaaaaa4yruuzv353vx4cf3tcsimt5xqvls6reilpxccqhxbyfk6rzn57qq`.
Oracle, A1 Flex ve platform imajları için PV aktarım şifrelemesi
desteğini genel olarak belgeliyor; ayrıca bir imajda bu özellik desteklenmese
bile ayarın düzenlenebilir görünebildiğini belgeliyor. Oracle'dan, önceki
400 hatasının **opc-request-id** değeriyle, bu kesin imaj ve mevcut
VM için şifreli PV veri diskinin desteklenip desteklenmediğini ve
ayrı güncellemenin gerekip gerekmediğini doğrula. Hesap/anahtar paylaşma.
Ben Oracle Support'a ulaşmadım.

- Destek bu **mevcut VM için** doğrulanırsa yapılandırma
  `attachment_type = "paravirtualized"` ve
  `is_pv_encryption_in_transit_enabled = true` kalır.
- Oracle aynı VM'de bir `UpdateInstance` düzeltmesi önerirse önce
  etkisini incele ve **ayrı Owner onayı** al. Çalışan VM yeniden
  başlatılabilir; OCI'nin aygıt/VNIC sıralama uyarısı nedeniyle boot
  diski ve erişim geri dönüşü önceden kontrol edilmeli. Paket hiçbir
  güncelleme komutu çalıştırmaz veya zorlamaz.
- Sağlayıcı 6.35.0'da VM'nin üst düzey
  `is_pv_encryption_in_transit_enabled` alanı `ForceNew`dır.
  Bu alanı mevcut VM'ye ekleyip Terraform üzerinden deneme. İç
  `launch_options` güncellemesinin sağlayıcıda yolu vardır, fakat
  canlı destek ve yeniden başlatma riski ayrı konudur.
- Destek doğrulanmazsa diski bağlı olmayan durumda bırak. Şifrelemeyi
  kapatma, iSCSI/CHAP'ı veya diskteki AES-256 şifrelemeyi aktarım
  şifrelemesine eş sayma, formatlama yapma.

## 3. Yalnız Plan: 1/0/0

Mevcut stack'e v4 ZIP yüklenebilir. Destek açıkça doğrulanıncaya dek
`acknowledge_pv_attachment_compatibility` **false** kalır ve Terraform
bağlantıyı planlamayı durdurur. Destek doğrulanırsa önce yalnız
**Plan** al ve o işin JSON'unu güncel, aynı stack'ten alınmış state
ile kontrol et:

```bash
python3 review_plan.py tfplan.json --recovery-state existing-stack.tfstate \
  --attachment-only --compartment-ocid "$COMPARTMENT" \
  --availability-domain "$AD" --ssh-key-fingerprint "$FINGERPRINT"
```

Önceki stack değişkenlerinde varsa aynı `--ssh-source` ve ayrıca
onaylanmış `--https` değerini kullan. Tek izin verilen ekleme
`oci_core_volume_attachment.data`; yedi kaynak ve OCID aynı kalmalı.
Şifreleme, kimlik veya aygıt değişikliği; VM güncelleme, reboot,
replace; state drift; ilave disk ya da servis varsa dur. Sonuç ayrı
Apply yetkisi vermez. Mevcut 50+50 GB'a veya SKU'lara ek yoktur;
hesap düzeyindeki gerçek maliyet bu denetimle garanti edilmez.

Resmî başvurular: [İmaj](https://docs.oracle.com/en-us/iaas/images/ubuntu-2404/canonical-ubuntu-24-04-aarch64-2026-09-18-0.htm) ·
[A1 ve aktarım şifrelemesi](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/enable-intransit-encryption.htm) ·
[OCI bilinen sorunlar](https://docs.oracle.com/en-us/iaas/Content/Compute/known-issues.htm) ·
[OCI sağlayıcı 6.35.0](https://github.com/oracle/terraform-provider-oci/blob/v6.35.0/internal/service/core/core_instance_resource.go).
