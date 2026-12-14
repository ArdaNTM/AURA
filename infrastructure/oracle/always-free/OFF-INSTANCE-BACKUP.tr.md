# AURA: Sunucudan ayrı şifreli yedek

`aura-a1-pg-vault.sh` yalnız şifreli `.dump.age` ve SHA-256 üretir.
`aura-a1-pg-export.sh` dosyayı okunmuş bağımsız SHA-256 ile denetler,
Owner'a özel 0700 yerel staging dizinine byte-byte kopyalar; üzerine yazmaz.
Bir staging kopyası **henüz sunucudan ayrı yedek değildir**.

```bash
bash aura-a1-pg-export.sh kabul-01 "$BAGIMSIZ_SHA256" "$OZEL_STAGING"
```

- **Ücretsiz öncelik:** Şifreli dosyayı ve ayrı doğrulama kaydını,
  onaylı SSH üzerinden Owner'ın denetimindeki bağımsız depoya al.
  `age` gizli anahtarı AURA VM'de veya yedek hedefinde bulunmamalı.
  Alınan ciphertext SHA-256'sını alındığında kontrol et. Geri yüklemeyi
  üretim DB'sine değil izole deneme veritabanına yap.
- **OCI alternatifi, otomatik kapalı:** Oracle PAYG için ücretsiz **10 GB
  Standard** ve **aylık toplam 50.000 API isteği** yayımlıyor
  ([Always Free Object Storage](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)).
  Sadece Owner ayrı onay verirse mevcut, erişimi private bir Frankfurt
  Standard bucket'ı değerlendir. Tüm tenancy altında Standard kullanımına
  sürümleri ve bitmemiş multipart yüklemeleri, isteklerde listeleme ve
  indirmeyi de ekle. Muhafazakâr işaret: toplam Standard 8 GB ve 40.000
  aylık istek altında değilse yükleme yapma. Dar yetkili yedek kimliği
  kullan; public erişim veya pre-authenticated request açma. Soğuk katman,
  replication, otomatik versioning ve retention-lock bu planın parçası
  değildir; saklama/işlem ücretleri doğurabilir.
- Kaynak paketi bucket, IAM, scheduler veya off-instance upload oluşturmaz.
  Gerçek kota ve ücret doğrulanmadan otomatik bulut aktarımı yapılmaz.
  Canlı yedek ve ayrı yerdeki geri yükleme kabulü kanıtlanana kadar işaretleme
  `pending`; aynı disk kopyasını felaket kurtarma sayma.
