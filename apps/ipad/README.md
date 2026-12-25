# AURA iPad ve iPhone Swift Playground adayı

`AURA.swiftpm` önceki 0.3.4 mesaj kurtarma adayını tek kaynak paketinde birleştirir.
Ayrı paket kimliği mevcut pilotu değiştirmez. Türkçe cihaz içi dikte, geçici
eşleşme, kesinti ve iptalde metni boş taslağa geri alma korunur. Başka eşleşmenin
yanıtı yeni oturuma eklenmez. Ayarlanmamış ilk açılışta ağ bağlantısı kurulmaz.

```sh
python3 apps/ipad/scripts/package_candidate.py /tmp/AURA-iPad-0.3.4.zip
```

Arşivde tek `AURA.swiftpm` klasörü, on Swift kaynağı ve mevcut görsel katalog
vardır. Anahtar veya bağlantı adresi eklenmez. Kaynak arşivi ve Swift sözdizimi
denetimi, iPad'de imzalı kurulum veya fiziksel kullanım kabulü değildir.

## Ortak yanıt görünümü

- Mevcut yalnız metin taşıyan mobil pilot normal sohbeti göstermeye devam eder.
- Yerel hesap etiketi yalnız `core/decimal` model kimliği geldiğinde görünür.
  Görev kartı, sunucu hem tip çifti hem de doğrulanmış, bilinen görev durumu
  gönderdiğinde görünür; dış gönderim veya görev çalıştırma yetkisi vermez.
- Sağlayıcı metnindeki sahte etiketler kart oluşturmaz. Araştırma bağlamı varsa
  doğrulanmadığı belirtilir; mobil API gerçek alıntı listesi döndürmüyorsa
  kaynak bağlantıları ya da sahte atıflar üretilmez.
- Tamamlanmış, kısa bir yanıt ayrı kullanıcı eylemiyle yalnız boş düzenleme
  alanına kopyalanabilir; var olan taslak korunur ve hiçbir istek gönderilmez.

Dar bölünmüş iPad düzeni ve büyük erişilebilirlik metni, araçları açılır menüde
tutar. Yatayda klavyeyle daralan görünümde sohbet önceliklidir. Ayar/geçmiş
kapanınca yalnız daha önce odaktaysa giriş alanına dönülür. Fiziksel VoiceOver
ve klavye kabulü bu kaynak kontrolünden ayrı kalır.


Bir istek bağlantı nedeniyle kesilir veya bekleme elle iptal edilirse özgün
metin aynı oturumda yalnız boş yazma alanına geri döner. AURA kendiliğinden
yeniden göndermez. Eski istek veya sohbetin cevabı ve hata durumu yeni
oturumu değiştirmez. Oturum silme/değiştirme önceki içeriği bilinçli olarak
temizler; süre bitimi yeni oturum açmadan gizli anahtarı kaldırır.


iPhone aynı SwiftUI kaynaklarını, daha dar kenar boşluklarını ve kısa yazma
alanını kullanır. Sağ elde ana düğme sağ alttadır; ayardan sola alınabilir.
iPad bölünmüş görünümü iPhone olarak işlem görmez. Bu kaynak düzeni,
imzalı iPhone kurulumu veya cihaz kabulü değildir.


iPad ve iPhone aynı `POST /device/v1/chat` sözleşmesini kullanır. Eşleşme
kimliği ve geçici yetki yalnız o cihazın oturumundadır; çerez, HTTP kimlik
deposu, önbellek veya iCloud kullanılmaz. Cihazlara ayrı süreli anahtar
verilir. İstemci kendi başına sunucu anahtarı üretmez; gerçek sunucu eşleşmesi
ve fiziksel cihazlar arası kabul bu kaynak testinin parçası değildir.
