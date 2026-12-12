# AURA'ya bilgisayar, telefon ve tabletten erişim

Bu değişiklik web istemcisine Türkçe kurulum manifesti ve ana ekran simgeleri
ekler. Tek başına uzaktan bağlantı yetkisi vermez, çevrimdışı sohbet sağlamaz ve
telefon veya saat için yerel uygulama kurmaz.

## Doğrulama sırası

1. Önce ayrı bir Oracle Linux ARM64 adayında Core'u çalıştır ve başlatma
   kontrollerini geçir. Çıkarım sağlayıcısının çalışmasını Core'un çalışmasından
   ayrı kaydet. Hesap, model ve verilerin yedekten geri yüklenmesini dene.
2. Mevcut Core'u anonim internete açma. Uygulama ve API'yi tek bir HTTPS
   adresinde, yalnızca sahibine açık doğrulanmış bir oturum arkasında test et.
   Cihazlara Core anahtarı kopyalama; her cihaz sahibinin oturumuyla çalışmalı.
   Çıkış sonrası başka istemcide geçerli oturumun verisi açılmamalı.
3. PC, Android ve iPhone/iPad'den aynı adrese gir. Tarayıcı sunuyorsa PC veya
   Android'de uygulama olarak yükle; iPhone/iPad'de Safari'nin paylaş menüsünden
   **Ana Ekrana Ekle**. Kurulum görünmese bile tarayıcıdan erişimi ayrı dene.
   Mikrofon ve kamerayı yalnızca ilgili eylem başlatıldığında iste.
4. İki cihazda aynı kullanıcıyla oturum açarak aynı onaylı hafıza kaydını
   geri çağır. Çıkış, izin reddi, bağlantı kaybı ve tekrar bağlanmayı sınayarak
   veri veya cihaz erişimi sızıntısı olmadığını doğrula. Ses ve görüntünün hangi
   modda cihaz dışına gittiğini arayüzde açıkça göster.
5. Apple Watch için web istemcisinin kurulduğunu varsayma. Sonraki adayda
   ayrı watchOS istemcisi: kısa dikte/metin, kısa yanıt ve gerektiğinde telefona
   geçiş. Doğrudan bağlantı ancak gerçek saatte doğrulanınca desteklenmiş sayılır.
   Saatte birincil erişim için paylaşılan gizli anahtar veya sürekli mikrofon yok.

Manifest yalnızca görünüm, simge ve başlatma bilgisi taşır. Hizmet çalışanı
eklenmemiştir; özel sohbet, hafıza ve kullanıcı dosyaları web uygulamasının
kurulum önbelleğine kopyalanmaz. İnternet, cihazı ve Oracle Core'u birbirine
bağlamak için gereklidir; kişisel veriyi işleyen üçüncü taraf bir model hizmeti
ise zorunlu olmak zorunda değildir. 2 OCPU / 12 GB sunucuda model, Türkçe ses
ve görüntü işlemlerinin gerçek gecikmesini ayrı ayrı ölçmeden yeterli ilan etme.

Kaynaklar: [Apple iPhone ana ekran web uygulaması](https://support.apple.com/en-az/guide/iphone/iphea86e5236/26/ios/26)
ve [bağımsız watchOS uygulamaları](https://developer.apple.com/documentation/watchos-apps/creating-independent-watchos-apps).
