# AURA HTTPS sohbeti — yerel başlangıç sürümü

Bu komut var olan AURA Core’un ayrı metin kanalını gerçek HTTPS üzerinden
kullanır; model Core’da seçilir. Core ve Ollama 127.0.0.1’de kalır. Yalnız
güvenilen makineye bağlanır. Bu prototipi dış ağa, tünele veya ters vekile
açma: genel amaçlı bir üretim sunucusu olarak henüz kabul edilmedi. Mevcut
Core’u veya modelini kurmaz, başlatmaz, yeniden yapılandırmaz.

1. Core’un ayrı sohbet kanalını aç ve Owner anahtarından bağımsız
   `aura-chat-...` anahtarını yalnız servis hesabının okuyabileceği mevcut
   bir yerel dosyaya koy (`0600`); anahtarı komuta veya tarayıcıya girme.
2. Servis hesabı terminalinde `python3 -B scripts/https_chat/gateway.py new-device`
   çalıştır. Çıkan **cihaz anahtarını** yalnız yetkili kullanıcıya güvenli
   bir yoldan ver. Yalnız **SHA-256 özetini** 0600 izinli cihaz dosyasına
   ekle: `{"device_sha256":["<64 küçük hex karakter>"]}`. Her cihaz için ayrı
   anahtar üret. Bu işlem otomatik yetki vermez.
3. Yerelde tarayıcının güvendiği ve 127.0.0.1 IP SAN’ı olan bir sertifikayla:

   ```sh
   python3 -B scripts/https_chat/gateway.py serve \
     --cert /guvenli/tls.crt --tls-key /guvenli/tls.key \
     --core-key-file /guvenli/core-key --devices /guvenli/devices.json
   ```

4. Aynı makinede `https://127.0.0.1:8443/` aç, yalnız cihaz anahtarını yaz ve
   Türkçe mesaj gönder. Sertifika doğrulamasını atlama. Sekme kullanıcı
   anahtarını veya sohbeti dosyaya yazmaz; **Anahtarı ve sohbeti temizle**
   bu sekmedeki değerleri siler.
5. Cihazı iptal etmek için özetini özel cihaz dosyasından kaldır. Değişikliği
   0600 izinli geçici dosya üzerinden atomik olarak uygula. Yeniden başlatma
   gerekmez. İptal, Core’a ulaşmış çıkarımı durdurmaz; ağ geçidi yanıtı
   göndermeden önce izni yeniden kontrol eder.

Uç yalnızca metin sohbeti sunar. Otomatik hafıza, kalıcı görevler,
cihazlar arası erişim, ana AURA arayüzü ve Oracle kurulumu bu sürümde yoktur.

Tarayıcı yanıtı tamamlanmadan metin parçalarını gösterebilir. Akış için cihaz
geçidi ile Core'u birlikte güncelle. Eski Core akış döndürmezse aynı istek
otomatik tekrarlanmaz. Geçit her parçada cihaz iznini tekrar denetler; iptal
edilen anahtara sonraki metin parçası gönderilmez. “Yanıtı durdur” tarayıcıda
beklemeyi hemen bırakır; yerel sağlayıcının zaten başlamış işi, bağlantı
kesildiğini fark etmesine veya zaman aşımına bağlı olarak sürebilir.
Model çıktı sınırına gelirse gelen metin görünür, ancak **Eksik yanıt**
olarak işaretlenir ve konuşma kaydı düğmesi açılmaz. İstek otomatik
tekrarlanmaz; mesaj alanında kalır.

### İsteğe bağlı: hesapta kayıtlı konuşma parçaları

Varsayılan olarak kapalıdır. Yalnızca aynı yerel HTTPS geçidinden, ayrı v1
hesap cihaz anahtarlarıyla çalışır. Kayıtları açmak istiyorsan çalıştıran
Linux kullanıcısına ait özel bir dizin oluştur ve doğrulanmış başlatıcıya
(veya doğrudan `gateway.py serve` komutuna) `--saved-chat-dir` olarak ver:

```bash
mkdir -m 700 "$HOME/aura-saved-device-chat"
# Mevcut başlatma komutuna şunu ekle:
# --saved-chat-dir "$HOME/aura-saved-device-chat"
```

Derlenmiş `/cihaz` ekranında model yanıtı tamamlandıktan sonra **Bu konuşma
parçasını kaydet** düğmesi çıkar. Aynı hesaba kayıtlı diğer etkin cihaz
anahtarlarıyla parçayı **Kayıtlı konuşma parçalarını aç** düğmesinden
görebilir ve silebilirsin. **Kayıtlarda ara**, bu cihazda zaten açılmış
parçaları Türkçe harfleri dikkate alarak soru ve yanıt içinde arar. Arama
metni sunucuya gönderilmez veya tarayıcıya kaydedilmez; cihaz anahtarı
değiştiğinde temizlenir. Arama, açıkça seçilmiş sohbet alıntılarını
değiştirmez. Hesap başına 24 parça saklanır. Hiçbir sohbet
kendiliğinden kaydedilmez veya model bağlamına eklenmez. Diğer cihazda
**Bu kayıttan devam et** düğmesi, mesaj alanı boşsa önceki soruyu
düzenlenebilir taslağa getirir; doluysa taslağı korur. Kayıt bir sonraki
mesaj için alıntı olarak seçilir. AURA ancak ayrıca **Gönder**'e basarsan
yanıtlar. Cihaz anahtarı değiştiğinde kayıttan getirilen taslak temizlenir.
Anahtarı ekrandan
temizlemek, daha önce açıkça kaydedilmiş parçaları diskten silmez.
Diskteki parçalar özel dosya izinleriyle korunur, uygulama tarafından
şifrelenmez; sunucu hesabına erişimi olan kişiler bunları okuyabilir.
Bu özellik Owner hafızasına, araçlara veya görev yönetimine erişim vermez;
geçidin loopback sınırı da değişmez.

### Bu bilgisayara cihaz sohbetini kurma

Doğrulanmış statik Web ZIP’i olan kurulumda, `serve` komutuna
`--stock-web-bundle <zip> --stock-web-sha256 <özet> --stock-web-commit <commit>`
ekle. Ardından aynı makinede `https://127.0.0.1:8443/cihaz` aç. Tarayıcı
kurma seçeneği sunuyorsa **AURA Cihaz Sohbeti** olarak ekle. Uygulama yalnız
`/cihaz` sayfasından açılır; eski ana sayfayı veya Owner arayüzünü açmaz.

Kurulum, çalışır durumdaki yerel geçide ve güvenilen HTTPS sertifikasına
ihtiyaç duyar. Çevrimdışı sohbet veya arka plan hizmeti içermez. Cihaz
anahtarı yeni açılışta yeniden girilir; bir servis çalışanına ya da onun
önbelleğine yazılmaz. Bu yerel paket başka cihazların ağ üzerinden erişimini
açmaz; iPhone/iPad veya Oracle kabulü yerine geçmez.

## Kişisel görev listesi

Görevleri yalnızca operatör açar. Ayrı, 0700 izinli dizini oluşturup
doğrulanmış paket başlatıcısına (veya doğrudan `gateway.py serve` komutuna)
`--tasks-dir` olarak ver:

```sh
mkdir -m 700 "$HOME/aura-device-tasks"
# Başlatıcının diğer zorunlu bayraklarına ekle:
# --tasks-dir "$HOME/aura-device-tasks"
```

Stok Web paketinde `/cihaz` sayfasında geçerli bir v1 cihaz anahtarı girip
**Görev listesini aç** düğmesini kullan. Başlık ekle, tamamlandı işaretle, tamamlanan bir görevi yeniden aç veya sil.
**Başlığı düzenle** görevi silmeden veya tamamlanma durumunu değiştirmeden
yeni başlığı kaydeder. Başlık başka bir cihazda değişmişse eski düzenleme
reddedilir; listeyi yenileyip yeni başlık üzerinden düzenle.
**Görevi yeniden aç** başlığı ve kaydı değiştirmez; yalnız görevi açık duruma
getirir. Diğer cihazda güncel durumu görmek için listeyi yenile. Aynı sunucu
hesabına ait geçerli diğer cihaz anahtarı da aynı listeyi görür;
başka hesap ve eski tip anahtarlar listeye erişemez. Liste en fazla 64 kayıt
tutar. Açık görevde **AURA’dan yardım iste**, sohbet alanı boş ve kayıtlı
alıntı seçili değilse görev başlığından düzenlenebilir bir plan taslağı
oluşturur. Yalnız **Gönder** ile başlık normal sohbet mesajı olarak modele
gider. Görev çalıştırılmaz, düzenlenmez veya tamamlanmaz. Cihaz anahtarı
değiştiğinde görevden oluşturulan taslak temizlenir. Gateway hiçbir işlemi
kendiliğinden başlatmaz; zamanlama ya da bildirim yoktur.

Görevler ayrı dizinde, hesaba özgü 0600 kipli dosyalarda kalır; disk üzerinde
uygulama şifrelemesi uygulanmaz. Yedekleme ve geri yüklemede bu dizini ayrı
koru; sohbet kayıtları veya Core veritabanı yedeğine dahil değildir.
Bu özellik uzaktan erişim açmaz; yerel HTTPS sınırı değişmez.

Kayıtları açtıktan sonra en çok üç kısa parçada **Sonraki mesaja alıntı ekle**
düğmesini seç. Mesajın üstündeki önizleme, parçaları seçtiğin sırada gösterir.
Her parçayı ayrı kaldırabilir ya da **Alıntıları temizle** ile vazgeçebilirsin.
Gönderdiğinde sunucu, etkin v1 cihaz anahtarının hesabına ait parçaların
tamamını bir kerede bulur ve yalnız o tur için yerel Ollama'ya alıntı olarak
iletir. Kayıtlar kendiliğinden açılmaz ve seçim sonraki istekte yeniden
kullanılmaz. Eski ya da iptal edilen cihaz anahtarı kabul edilmez; başka
hesaba ait veya silinmiş tek bir parça bile varsa bütün istek modelden önce
reddedilir. Alıntısız otomatik yeniden gönderim yapılmaz. Üç parçanın birlikte
8 KiB sınırına sığması gerekir. Yeni tur otomatik kaydedilmez; elle kaydedersen
yeni soruyu ve görünen yanıtı kaydedersin, kaynak kaydı tekrar eklenmez.
Yanıtın kendisi alıntıdan metin içerebilir. Araç, görev yürütme, Owner
veya bir dış modele gönderim izni verilmez.

## Cihaz oturumları

`/cihaz` sayfasında v1 cihaz anahtarını girdikten sonra **Cihaz oturumları**
bölümünü aç ve **Cihaz oturumlarını getir** düğmesini kullan. Aynı hesaba
ait etkin cihazların kayıt adları ve yerel saatte bitiş zamanları görünür;
şu an kullandığın anahtar **Bu cihaz** olarak işaretlenir. Liste kendiliğinden
okunmaz, tarayıcıya kaydedilmez ve anahtar alanı değişince temizlenir.
Eski izin listesi, süresi dolan veya iptal edilen anahtar bu listeyi açamaz.

**Bu cihazın oturumunu kapat** düğmesini kullanıp **Anahtarımı iptal et**
ile onaylarsan, sayfa yalnızca kullandığın anahtarı sunucudan kaldırır.
Kopyalanmış nüshası da çalışmaz. Diğer cihazların oturumlarına, ortak
görevlere ve kayıtlara dokunulmaz. **Anahtarı ve sohbeti temizle** ise
yalnızca sayfayı temizler, anahtarı sunucuda iptal etmez.
Buradan cihaz anahtarları, özetleri ve Owner bilgileri gösterilmez.
Yeni anahtar vermek, anahtarı değiştirmek veya başka bir cihazı iptal
etmek yalnız yerel operatör komutlarıyla yapılır. Sunucu aynı 0700 cihaz kayıt dizininde Owner
komutuyla ortak özel kilidi kullanır; dizin yazılamıyorsa iptal
doğrulanmaz ve mevcut erişim kontrolleri değişmez.

Yeni cihaza veya `--accept-device-key-file` kullanan yerel kurulum
kontrolüne anahtar vermek için operatör doğrudan **henüz bulunmayan**
bir özel dosya oluşturabilir:

```sh
python -IB scripts/https_chat/gateway.py issue-session \
  --registry /guvenli/v1-cihazlar.json --device kurulum-kontrolu --seconds 600 \
  --key-file /guvenli/ozel-anahtarlar/kurulum-kontrolu.key
```

Hedefin üst dizini aynı operatör hesabına ait, bağlantısız ve 0700,
dosya ise 0600 kipindedir. Çıktıda anahtar gösterilmez; dosyayı
paylaşma veya günlük sistemine ekleme. Eski dosya üzerine yazılmaz.
Aynı cihaz adıyla yeni bir dosyaya başarılı üretim eski anahtarı
hemen devre dışı bırakır; farklı cihazlar etkilenmez. Bir işlem
zorla yarıda kesilirse, yeni dosya bulunması tek başına etkin
olduğunu kanıtlamaz. Geçidi değiştirmez veya bir cihazla bağlantı
kurmaz. `--key-file` olmadan, anahtar yalnız etkileşimli terminalde
gösterilir.

### Kaybolan cihazlardan erişimi kaldır

Bir cihazın güvenilir anahtarı hâlâ sendeyse, yerel operatör terminalinde
`retain-session` ile kalan cihazları topluca iptal edebilirsin. Önce yalnızca
önizleme al; çalıştırmak istediğin işlemin hedeflerini kontrol et:

```sh
python -IB scripts/https_chat/gateway.py retain-session \
  --registry /guvenli/v1-cihazlar.json --keep-device tablet \
  --keep-key-file /guvenli/ozel-anahtarlar/tablet.key
```

Sonuçtaki `revoke_devices` listesini gözden geçir. Onaylamak için aynı
komuta `--approve-sha256` ve `review_sha256` değerini ekle. Arada bir anahtar
yenilenmişse, aynı cihaz adı kullanılsa bile eski onay geçersizdir. Saklanacak
anahtarın en az bir dakikası kalmış olmalı; gerekirse önce onu yenile.
Diğer cihazların iptali tek seferde uygulanır. Görevler, kayıtlı notlar ve
hesap kimliği değişmez. İptal edilen cihaz için gerekirse `issue-session`
ile yeni anahtar üret. Bu işlem için bir tarayıcı yönetim yolu yoktur.

### Seçtiğin uygulama penceresinde görsel yardım

Görsel sağlayıcı etkinse `/cihaz` sayfasında **Ürün fotoğrafını incele** bölümünü aç.
Tek kare iznini işaretle ve **Pencereyi seç ve tek kare al** düğmesiyle tarayıcının
seçicisini aç. Yalnızca gerek duyduğun bilgileri içeren tek bir uygulama penceresini
seç. Tüm ekran, tarayıcı sekmesi, sesli paylaşım veya türü doğrulanamayan yüzeyler
kabul edilmez. İlk kare alınır alınmaz paylaşım durdurulur.

Kare cihazda önizlenir; **Fotoğrafı incele** düğmesine basmadan gönderilmez.
Sonradan vazgeçersen kareyi kaldırabilirsin. Pencere seçicisi desteklenmiyorsa
kaydettiğin JPG veya PNG ekran görüntüsünü dosya olarak seçebilirsin. Bu akış
görüntüyü mevcut ürün algılayıcısı ile inceler; metin okuma, pencere kontrolü,
sürekli ekran izleme veya otomatik görev çalıştırma sağlamaz.

### Kişisel görevlerini ve kayıtlı konuşmalarını indir

Kurulu Web istemcisinde `/cihaz` sayfasındaki **Hesap verilerini dışa aktar**
bölümünü aç. Kayıtlı konuşmaları, kişisel görevleri veya ikisini seç.
**Dışa aktarımı hazırla** ile yalnızca seçilen listeleri mevcut cihaz
oturumu üzerinden oku. Sayıları kontrol edip **JSON dosyasını indir** ile
dosyayı tarayıcının indirme yöneticisine ver; bu adım sunucuya yeni istek
göndermez. Anahtar değişince hazırlanmış indirme iptal edilir.

Dosya şifrelenmemiştir; yalnızca açıkça kaydedilmiş soru ve yanıt metni,
görev başlıkları ve tamamlanma durumlarını içerir. Oturum anahtarları,
hesap/kayıt kimlikleri ve kaydedilmemiş sohbet dahil değildir. Bu kişisel
kopya, şifrelenmiş operatör yedeği veya geri yükleme paketi değildir.

### Şifreli arşivden açık görevleri kopyalama

`/cihaz` sayfasında **Şifreli arşivi bu cihazda aç** bölümüne yalnızca
kendi AURA arşivini ve arşiv parolanı gir. Dosya ve parola tarayıcıdan
çıkmaz. Açık görevlerden 2–12 tanesini seçip listeyi incele. **Onayla ve
açık görevleri kopyala** düğmesi yalnız bu başlıkları, etkin cihaz
anahtarının hesabına tek işlemde ekler. Tamamlanmış görevler, konuşmalar,
kaynak hesabın kimliği ve arşiv parolası işleme dahil değildir.

Sistem eski görevleri değiştirmez ve görevleri çalıştırmaz. Yinelenen başlık
veya yetersiz yer varsa tüm işlem reddedilir. Yanıt alınamazsa yeniden
göndermeden önce görev listesini yenile; ağ hatası işlemin geri alındığı
anlamına gelmez. Numara, süre ve tamamlanma durumunu içeren sunucu
yedekleri için mevcut işletimci yedekleme/kurtarma işlemini kullan.
