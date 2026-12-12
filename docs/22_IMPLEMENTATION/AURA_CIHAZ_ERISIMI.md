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

## Çok cihazlı aday için geçiş sınırı

Bu akış henüz uygulanmadı. En küçük doğrulanabilir aday, yalnızca sohbet
isteklerini kabul eden HTTPS istemci geçidi ve iki ayrı tarayıcı oturumudur.

- Geçit sahibi sunucuda doğrular; her cihaza ayrı, süreli ve iptal edilebilir
  bir oturum verir. İstemciden gelen kullanıcı kimliği, yetki ve yerel ağ
  başlıkları güven kaynağı değildir. Sunucu aynı hesap kimliğini doğrulanmış
  oturumdan çıkarır. Tarayıcı oturum anahtarı JavaScript'e veya bir URL'ye
  konmaz; durum değiştiren istekler aynı kaynak ve CSRF denetiminden geçer.
- Core loopback'te kalır. Geçit tüm Core yollarının vekili değildir ve
  `local_owner` yetkili genel bir anahtarı uzaktaki istemciye vermez. Kamera,
  mikrofon, komut yürütme, Owner Security ve masaüstü denetimi Core'a
  uzaktan açılmaz. Adayın kabul listesinde yalnızca işleve özel erişim olur.
- İlk kabulde iki oturumla aynı onaylı sohbet hafızasını geri çağır. Birinin
  oturumunu iptal ettikten sonra diğerinin çalışmaya devam ettiğini doğrula.
  Oturumsuz, süresi dolmuş ve farklı kaynaktan yapılan istekleri; ayrıca
  yerel yetki gerektiren yolların erişilemez kaldığını test et. Başarılı HTTP
  testi tek başına gerçek fiziksel cihaz veya Oracle kabulü değildir.

Mevcut `/api/assistant/respond` ve `/api/assistant/respond/stream` uçlarını
doğrudan geçide bağlamayın: ikisi de yerel sahibin Evolution kontrol
cümlelerini yorumlayan bir yol içerir. Loopback'ten bağlanan vekil, istemciyi
yerel gösterir. Uzak sohbet, bu kontrol yoluna girmeyen ayrı bir giriş
noktasını ve sunucunun doğruladığı oturum kapsamını kullanmalı. Entegrasyon
testi uzaktaki sohbet yolunun bir yönetim işlemi başlatmadığını doğrulamalı.

### İlk yerel adım: yalnızca metin konuşması

Varsayılan durumda `POST /api/device/conversation` kayıtlı değildir. Yalnızca
izole doğrulama adayında `AURA_DEVICE_CONVERSATION_ENABLED=1` ve
`AURA_DEVICE_CONVERSATION_TOKEN` ile açılabilir. İkinci değer, Core'un mevcut
`AURA_API_BEARER_TOKEN` değerinden farklı olmalıdır. Yeni anahtarı
`python -c 'from secrets import token_urlsafe; print("aura-chat-" + token_urlsafe(32))'`
ile özel olarak oluştur. Bunu tarayıcıya, uygulama ayarlarına, depoya, komut
satırına veya URL'ye koyma. Bu, operatörün yerel testte girdiği ve ileride sunucu
tarafındaki geçide verilecek ayrı bir servis anahtarıdır; cihaz oturumu değildir.

Core ve Ollama yalnızca loopback dinlemeye devam eder. Core adayını
`AURA_RUNTIME=ollama` ve portu belirtilmiş yerel `AURA_BACKEND_ENDPOINT`
ile çalıştır. Ollama üzerinde [bulut özelliklerini kapalı tut](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)
(`OLLAMA_NO_CLOUD=1`); uç nokta kullanıcı metnini göndermeden önce yerel
model bilgilerini ayrıca doğrular ve ortam proxy'lerini kullanmaz. İstek
loopback üzerinden, ayrı `X-AURA-Conversation-Token` başlığı ve
`application/json` içerik türüyle yalnızca `{"message":"Merhaba"}` gibi bir
metin nesnesi kabul eder. Yetki, araç, model, ağ hedefi ve hafıza istemciden
seçilemez. Yanıt `{"assistant_reply":"…"}` biçiminde, önbelleksiz metindir.
İlk adayda hafıza okuma/yazma veya komut yürütme yoktur.

Bu uç noktayı internete veya doğrudan cihazlara açma. Aşağıdaki yerel
oturum kayıtları henüz HTTPS geçidine veya cihazlara bağlanmadı; gerçek
cihaz kabulü yapılmadı.

### Yerel terminalden deneme

Operatör, paketi test etmek için tarayıcı veya ek Python paketi olmadan
terminalden aşağıdaki komutu çalıştırabilir. Portun kendi AURA adayına ait
olduğunu anahtarı girmeden önce kontrol et.

```sh
python scripts/aura_device_chat.py --port 8000
```

Yerel Core farklı bir port kullanıyorsa onu yaz. Tamamen yerel
`127.0.0.1` adresine bağlanan, **önceden doğrulanmış özel bir tünelin**
varsa aynı şekilde onun yerel portunu yaz (örneğin `--port 18000`).
İstemci tünel açmaz, uzak sunucu/URL veya proxy kabul etmez ve HTTP
yönlendirmelerini izlemez. Yalnızca `aura-chat-` önekli yeni sohbet anahtarını
gizli terminal istemine gir; eski etiketsiz anahtarı kullanmak yerine bu
izole doğrulama adayında yeni bir anahtar üret. Core Owner anahtarını
kullanma. Anahtar gizli olarak yazılamıyorsa istemci isteği göndermeden durur.

Yanıt beklerken **Ctrl+C** istemcinin beklemesini keser ve seni `Sen:`
istemine döndürür; aynı mesaj kendiliğinden yeniden gönderilmez. Sunucudaki
işlemin de durduğu anlamına gelmez; Core hâlâ meşgulse yeni isteği reddedebilir.
Mesaj yazma istemindeyken Ctrl+C veya `/çık` sohbeti kapatır.

Her satır ayrı bir metin isteğidir. Önceki konuşmalar yeni isteğe eklenmez,
dosyaya kayıt yapılmaz ve araç çağrısı desteklenmez. Terminalin kendi ekran
geçmişi görünür mesajları tutabilir. `/çık` veya `Ctrl+C` oturumu kapatır.
Bu operatör aracı güvenli çoklu cihaz oturumu veya HTTPS geçidi değildir;
telefon, tablet ve saat desteğinin tamamlandığı anlamına gelmez.

### İkinci yerel adım: sunucu tarafı oturum kayıtları

`ConversationDeviceSessions`, ilerideki ayrı sohbet geçidinde kullanılmak
üzere yalnızca süreç belleğinde çalışan ve varsayılan kapalı bir kayıt
bileşenidir. Onaylı sunucu kodu, ancak hesap ve cihazı kendi doğruladıktan
sonra kapalı bileşenin yerine açık bir örnek oluşturup oturum verebilir.
Kayıt, istemci beyanından yetki çıkarmaz ve yalnız `conversation` kapsamı
taşır. Mevcut loopback yolu bu bileşene bağlanmamıştır; tarayıcıya Core
anahtarı ya da ayrı sohbet servis anahtarı verilmez.

Her hesap/cihaz çifti bir etkin oturum tutabilir. Bir cihazı iptal etmek
aynı hesabın diğer cihazını etkilemez. Yeni kayıt otomatik olarak başka
bir cihazı atmaz; aynı cihazın yeniden anahtarlanması yalnız açık yenileme
kararıyla olur. Süresi geçmiş oturumun iptali başarılı sayılmaz; aynı cihaz
için yeni, bağımsız oturum verilebilir. Varsayılan ömür 15 dakika,
mutlak üst sınır 1 saattir;
kullanım sürenin sonunu ileri taşımaz. Varsayılan kapasite 32, kesin üst
sınır 128 kayıt. Son kullanma süresi dolan kayıtlar yeni işlem sırasında
temizlenir. Süreç yeniden başlarsa eski kimlikler geçersizdir.

Tek sefer verilen sır 32 rastgele bayt içerir. Bellekte sır yerine,
her sürece özel anahtarlı özeti saklanır. Dönüş nesnesinin yazı gösterimi
sırrı gizler; otomatik JSON/pickle serileştirmeyi kabul etmez. Sırrı
log'a, URL'ye, tarayıcı JavaScript alanına veya yerel depolamaya yazma. Gelecekteki HTTPS geçidi,
her istekte geçerli oturumu yeniden denetlemelidir; önceki bir denetimin
döndürdüğü anlık kayıt iptalden sonra yeni işlem yetkisi değildir.

Sentetik iki istemcili ömür/iptal yalıtımı, depo kökünden:

```bash
PYTHONPATH=core/src python -B -m unittest discover -s core/tests -p test_device_sessions.py -v
```

Bu adım giriş, tarayıcı çerezi, CSRF, paylaşılan hafıza, birden fazla
sunucu süreci veya sağlayıcı bağlantısı eklemez. Gerçek cihaz ve Oracle
kabulü yapılmamıştır.

### Nesne kamerasında ön ve arka kamera tercihi

Görüntü stüdyosunda, kamerayı açmadan önce **Kamera tercihi** listesinden
Otomatik, Arka kamera öncelikli ya da Ön kamera öncelikli seçilebilir.
Öncelik seçimleri donanım zorunluluğu değildir; tarayıcı uygun kamerayı
seçer. Tercih değiştirmek kamerayı açmaz, izin istemez veya görüntü
göndermez. Kamerayı durdurduktan sonra yeniden açmak gerekir.

Tarayıcı izin vermezse, kamera bulunamazsa veya kamera başka bir
uygulamada kullanılıyorsa AURA Türkçe bir sonraki adımı gösterir.
Kamerayı açmak, tek kareyi almak ve onu yerel modele göndermek üç ayrı
işlem olarak kalır. İzin verilmediğinde kare oluşmaz. Gerçek Android,
iPhone veya iPad donanımındaki kamera seçimi ayrı doğrulanmalıdır.
