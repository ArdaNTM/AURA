# Yerel HTTPS sohbeti: süreli cihaz anahtarları

Bu kayıt, aynı yerel kullanıcıya ait cihazları ayrı anahtarlarla yetkilendirir.
Yalnız HTTPS metin sohbeti için geçerlidir; Owner rolü, hafıza, görev veya uzak
erişim izni vermez. Mevcut SHA-256 izin listeleri çalışmaya devam eder, ancak
süreli kayıt yalnız açık operatör işlemiyle oluşturulur.

Özel konumda kullanıcıya ait, 0700 izinli bir dizin oluştur. Ortak bilgisayarda
başkalarının erişebileceği bir yere anahtar veya kayıt yazma:

```bash
install -d -m 700 "$HOME/.local/share/aura-https-sessions"
REG="$HOME/.local/share/aura-https-sessions/devices.json"
python3 -B scripts/https_chat/gateway.py init-sessions --registry "$REG" --account ev
python3 -B scripts/https_chat/gateway.py issue-session --registry "$REG" --device pc --seconds 3600
python3 -B scripts/https_chat/gateway.py issue-session --registry "$REG" --device tablet --seconds 1800
```

Her komut için kayıt dosyasının üst dizini bağlantısız, aynı kullanıcıya ait
ve 0700 kipli olmalıdır. Yeni anahtar yalnız etkileşimli terminalde gösterilir;
anahtarı yalnız geçitteki cihaz anahtarı alanına gir, mesaj veya loga yapıştırma. Kayıtta yalnız tek hesap etiketi,
cihaz etiketi, kısa ömür ve anahtar özeti tutulur; sohbet metni tutulmaz.
Mevcut HTTPS başlatıcıya `--devices "$REG"` ver. Kullanıcı hesabı etiketi
yereldir; Core Owner kimliği ile bağlanmaz.

Bir cihaz için `issue-session` komutunu yeniden vermek eski anahtarı
hemen geçersiz kılar. Süre 60 saniye ile 7 gün arasındadır (varsayılan bir saat).
İptal için:

```bash
python3 -B scripts/https_chat/gateway.py revoke-session --registry "$REG" --device pc
```

Geçit yeniden başlatılmadan izinler bir sonraki istekte ve akışın sonraki
parçasında yeniden değerlendirilir. Kesilmeden önce görülen metin geri alınmaz.
Canlı Oracle, gerçek uzak iPad/PC veya Owner kimlik eşleme testi değildir.

### Seçili kayıtların taşınabilir şifreli kopyası

`/cihaz` altında kaydedilmiş konuşmaları ve/veya kişisel görevleri seç, listeyi hazırla
ve sayımları kontrol et. **Şifreli arşivi indir** seçeneği en az 16 karakterli ayrı
bir parola ve doğrulama ister. Tarayıcı AES-256-GCM ile dosyayı kendi içinde şifreler;
parola ya da arşiv sunucuya yüklenmez. JSON indirme seçeneği ayrıca şifrelenmemiş olarak işaretlidir.
Sürüm 1 formatı SHA-256 ile 600.000 PBKDF2 adımı, her dosya için 16 baytlık rastgele
tuz ve 12 baytlık rastgele nonce kullanır. Kaybolan parola AURA tarafından kurtarılamaz.

Başka bir cihazda **Şifreli arşivi bu cihazda aç** üzerinden aynı dosyayı ve parolayı
seç; içerik yalnızca tarayıcıda gösterilir, hesaba aktarılmaz. Bozuk dosya veya yanlış
parola içerik göstermez. Geçici sohbet, cihaz/Owner anahtarları, oturumlar ve iç sistem
kimlikleri bu formatta yer almaz. Kayıt metnine kendin eklediğin özel bilgileri ayrıca kontrol et. Bu bireysel bir kopyadır; sunucu yedekleme ve geri
yükleme işleminin yerine geçmez.

### Yanlış çevrilen ses bölümünü yeniden dene

Elle yazıya çevrilen kaydın incelemesi açıkken bu sekmede ilk WAV'ı dinle,
başlangıç ve bitişi seç ve yalnız bu bölümü yeniden yazıya çevir. AURA en çok
üç farklı bölümü işler. Bir deneme başarısız olursa düzenlediğin metin kalır.
Başarılı çeviri ayrı görünür; mevcut metnin yerini alması için ayrıca seçmen
gerekir. Bu adım konuşma başlatmaz veya mesajı göndermez. İncelemeyi kapatınca
ya da sekmeyi değiştirince incelemeye ait ses bırakılır; dosya kalıcı saklanmaz.

### Ses kaydından ortak görev listesine

`/cihaz` sayfasında kendi WAV kaydını yazıya çevir. İnceleme metnindeki kısa
bir satırı seçip **Görev taslağı hazırla** düğmesine bas. Seçim yoksa en fazla
160 karakterli tek satır olduğu sürece tüm metin alınır. Otomatik kısaltma, tarih
yorumlama, görev yürütme veya bildirim yoktur. Taslak yalnız tarayıcıda görünür;
metni düzenleyebilir ya da vazgeçebilirsin. **İncelenen görevi listeye ekle**
düğmesi sadece onayladığın başlığı mevcut kişisel görev listesine yazar.
Ses, diğer satırlar ve sohbet taslağı görev kaydına eklenmez.

### Bir ses kaydı için kısa tanıma terimleri

Cihaz sayfasında WAV'ı seçince yerel Whisper destekliyorsa **Bu kayıttaki özel
terimler** görünür. En çok üç kısa adı virgülle ayır (örneğin AURA, İğdır,
MetaHuman) ve **Terimlerle yazıya çevir** düğmesini seç. Terimler yalnız bu
dönüştürmeyle yerel Whisper'ın sözcük ipucu listesine gider. Sonuç düzenlenebilir
metin olarak kalır; chat, görev kaydı ve yeni ses isteği başlatmaz. Terim
kullanımı isteğe bağlıdır, sonraki isteklerde taşınmaz ve doğru tanımayı garanti
etmez. **Yazıya çevir**, doğrudan sesli sohbet ve kırpım denemeleri terimsiz kalır.

### Bir planı ortak görev listesine ekle

`/cihaz` sayfasında kendi görev listeni aç, **Bir görev planını listeye ekle** bölümüne
2–12 farklı başlığı sırayla gir. **Planı incele** yalnızca tarayıcıda gözden geçirme
listesini açar; **İncelenen planı listeye ekle** düğmesi hepsini tek işlemde yazar.
Bir başlık zaten kayıtlıysa veya yeterli yer yoksa hiçbir satır eklenmez.
İkinci cihaz mevcut görev listesini yenilediğinde aynı sırayı görür. Bu işlem
sohbet başlatmaz, hatırlatıcı oluşturmaz ve görevleri çalıştırmaz.

### Tek ses kaydını duraklayınca incelemeye al

**Dinle ve incelemeye hazırla** düğmesi yalnız bu tur için mikrofonu açar. Ses
sonrası duraklama algılanınca (veya **Durdur ve incelemeye hazırla** seçilince)
mikrofon kapanır ve seçilen kaydın tamamı yerel Whisper'a bir kez gider. Belirgin
bir ses yoksa kayıt gönderilmez; üst sınır 15 saniyedir. Yazı düzenlenebilir
inceleme alanında kalır; ses dosyası tekrar kullanmak için tutulmaz, sohbet
gönderilmez ve mikrofon yeniden açılmaz. Kayıt iptal edilebilir. Sadece cihazda
kayıt bırakmak için ayrı **Bir kez dinle** düğmesini kullan.

### Ses metninden birden fazla ortak görev

Yazıya çevrilen metinde yalnız kullanmak istediğin bölümü seç ve **Seçimden
görev planı hazırla** düğmesine bas. Düzenleyicide her görevi ayrı satıra yaz:
AURA konuşmayı kendiliğinden bölmez ve noktalama işaretini görev sınırı saymaz.
**Ses planını incele** ile sırayı ve 2–12 başlığı kontrol et; düzenleme yaparsan
önceki önizleme geçersiz olur. **İncelenen ses planını listeye ekle** onayından
önce hiçbir başlık kaydedilmez. Onaydan sonra hepsi bir işlemde kaydedilir ve
aynı hesabın diğer cihazında liste yenilenince aynı sırayla görünür.
Cihaz anahtarı değiştiğinde yerel taslak temizlenir. Sohbet veya görev çalışmaz.
