# AURA-035: iPhone için yerel kurulum

**Durum: açık.** Swift kaynak ve paket testleri, iPhone’da imzalı kurulum veya
Mac olmadan ücretsiz ve kalıcı dağıtım kanıtı değildir.

## Ücretsiz ve geçici: Xcode Personal Team

1. Desteklenen bir Mac’te Swift Playground uygulama projesini Xcode’da aç.
2. Xcode’da kişisel Apple hesabıyla giriş yap ve **Personal Team** ile
   otomatik imzalamayı seç. Ayrı aday paket kimliğini koru; Xcode bu kimliği
   kullanamıyorsa yalnız yerel test kopyasında çakışmayan bir kimlik seç.
   Apple giriş bilgilerini, sertifikaları veya profilleri depoya koyma.
3. Fiziksel iPhone’u Mac’e eşleştir ve Apple’ın istediği cihaz ayarlarını
   cihaz sahibinin kontrolünde yap. Xcode’da gerçek iPhone’u hedef seçip **Run**
   ile geliştirici kurulumunu başlat.
4. İlk açılışı özel adres ve anahtar vermeden denetle: hesap/bağlantı yok,
   yazma alanı erişilebilir, uygulamayı kapatıp açınca eski oturum dönmüyor.
   Daha sonra özel eşleşme ayrıca yetkilendirilirse yalnız o cihaza verilen
   geçici anahtar kullanılır.
5. Personal Team profili verildikten **yedi gün** sonra dolar; Xcode’dan
   yeniden derleme ve kurulum gerekir. Bu yöntem dağıtım değildir.

[Apple: geliştirici hesabı ve Personal Team sınırları](https://developer.apple.com/help/account/basics/about-your-developer-account/)
· [Apple: Xcode ile fiziksel cihazda çalıştırma](https://developer.apple.com/documentation/xcode/running-your-app-on-simulated-or-physical-devices)
· [Apple: Swift Playground uygulamasını Xcode’da açma](https://support.apple.com/guide/playgrounds/itc24a6f1243/mac)

## Diğer yollar

- **iPad:** Swift Playground’da `AURA.swiftpm` için **Run App**, aynı iPad’de
  kaynak uygulamayı çalıştırır. Bu, iPhone’a imzalı bir uygulama kurmaz.
  [Apple: iPad’de uygulamayı çalıştırma](https://support.apple.com/guide/playgrounds-ipad/itc650868b1f/ipados)
- **TestFlight / App Store:** Apple Developer Program üyeliği gerekir;
  ücretsiz Personal Team yerine geçmez.
  [Apple: beta testi ve dağıtım](https://developer.apple.com/documentation/xcode/distributing-your-app-for-beta-testing-and-releases)
- **AB web dağıtımı:** Apple üyelik, uygunluk ve noter onayı koşulları uygular;
  bir ZIP’i internetten indirerek native uygulama kurma yöntemi değildir.
  [Apple: AB’de web dağıtımı](https://developer.apple.com/support/web-distribution-eu/)

Mac erişimi ve iPhone üzerinde imzalı açılış doğrulanana dek yalnız kaynak
paketinden söz edilir. Geçici geliştirici kurulumu elde edilse bile ücretsiz
kalıcı dağıtım olarak işaretlenmez. Tarayıcı pilotu da native kurulum değildir.
