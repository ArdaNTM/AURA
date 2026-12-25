# AURA-042: cihaz başına süreli oturum adayı

Core’da cihaz yüzeyi varsayılan olarak kapalıdır. Yalnız yalıtılmış bir
örnekte `AURA_DEVICE_SESSIONS_DB` verilirse, mevcut loopback politikası
altında `GET /device/v1/session` açılır. Yalnız kendine ait geçerli cihaz
bearer’ı geçer; Core yönetim erişimi, görev yürütme yetkisi ya da depolanan
anahtar buradan dönmez.

- Sahip işlemleri sadece yerel `core/scripts/manage_device_sessions.py`
  komutunda: ön hazırlık, cihaz oturumu çıkarma ve iptal. Ayrı 0700 dizin
  ve 0600 veri dosyası gerekir; sunucu kendisi oluşturmaz.
- Her cihaz ayrı rastgele, süreli bearer alır. Yerel araç sadece o yeni
  cihaz bearer’ını ayrı 0600 dosyaya yazar, stdout’a yazmaz. Core yönetim
  bearer’ı cihazla paylaşılmaz. Cihazın kimliği konuşma kimliği değildir.
- Aynı cihazda yeni oturum önceki oturumu iptal eder; diğer cihazlar
  etkilenmez. Sunucuda sadece bearer özeti saklanır. Geçerlilik süresi
  30 saniye ile 8 saat arasında; bitiş anında reddedilir. İptal ve
  gözlemlenmiş zaman sınırı yeniden açılışta korunur.
- Yerel test iki cihazı, iptali, son kullanımı ve yönetim rotasının
  bulunmadığını doğrular. Gerçek uzak erişim veya üretim kurulumu değildir.

## AURA-043: aynı sahibin iki cihazında geçmiş

Sohbet kimliği sunucu tarafından oluşturulur. Eşleştirilmiş cihaz kimliği veya
oturum kimliği sohbet olarak kullanılmaz. Aynı sahibin etkin iki cihazı aynı
sohbeti okuyabilir; başka sahip aynı kimliği verse de içerik alamaz. Mevcut
asistan sözleşmesi için en son sekiz mesajın `role/content` geçmişi sunucudan
üretilir. İstemci asistan rolünde mesaj yazamaz; alttaki kayıt arayüzü yalnız
güvenilen asistan çağrısı, geçerli cihaz oturumu ve beklenen sürüm ile çalışır.
Mevcut izole oturum veritabanı için yerel `prepare-history` bir defa
çalıştırılır; yeni adayda şema baştan kurulur.

## AURA-044: masaüstünden bağımsız sunucu akışı

Cihaz bearer’ı sunucuda sohbet başlatabilir ve aynı sahibin mevcut görev
durumunu salt okunur alabilir. Kullanıcı eylemi masaüstü gerektirdiğini
belirttiğinde bağlı masaüstü kanıtı yoksa 409 döner. Donanım, yönetim, görev
başlatma, sağlayıcı sonucu ve izin uç noktaları mobil rotaya bağlanmaz.
İstemci yalnız doğrulanan sunucu durumunu gösterir.

Test, masaüstü veya donanım sağlayıcısı olmadan gerçek Core HTTP uygulamasında
iki cihazın ortak geçmişiyle sohbeti, güvenli görev durumu okumayı ve masaüstü
isteğinin reddini çalıştırır. Test sağlayıcısı kullanılır; gerçek Windows
cihazı kapatılmadı, özel ağ yayına alınmadı.
