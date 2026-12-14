# AURA: iki ayrı yerel sohbet oturumu provası

Bu prova, güvenilen sunucu kodunun oturum deposu ile metin sohbeti
uç noktasını birleştirdiğini gösterir. Gerçek cihaz eşleştirme, tek hesapta
senkronizasyon, tarayıcı veya Oracle yayını değildir.

- Normal başlatmada davranış değişmez. Uç nokta varsayılan olarak kapalıdır.
- Güvenilen sunucu kodu, ancak sohbet uç noktası açıkken, kendi
  `ConversationDeviceSessions` nesnesini
  `create_api(..., trusted_device_sessions=registry)` ile sağlayabilir.
  Bu seçenek yalnızca süreç içinden verilir; ağdan oturum oluşturma veya
  iptal uç noktası yoktur.
- Sağlanan depoyla uç nokta yalnız `X-AURA-Device-Session` başlığındaki mevcut
  konuşma oturumunu kabul eder. Eski servis anahtarına ve Owner anahtarına
  dönmez; bu anahtarları bir cihaza veya tarayıcıya vermeyin.
- Prova dinleyicisi yalnız `127.0.0.1` üzerinde çalışır; vekil başlıklarını
  kabul etmez. Uç noktayı ters vekile, LAN’a veya internete açmayın. Tarayıcı
  kaynak başlıklarıyla gelen oturum istekleri provada reddedilir. Bu kontrol
  bir istemci kimliği ya da uzaktan erişim mekanizması değildir.
- İptal edilen oturum sonraki istekte kullanılamaz; diğer oturum etkilenmez.
  Sunucu model isteğini göndermişse iptal onu durdurmaz. İptal, yanıt
  verilmeden önce saptanırsa sunucu yanıtı teslim etmez. Önceden teslim
  edilmiş yanıtlar geri alınmaz.
- Metin bağlamı oturumlar arasında paylaşılmaz; bu kip kayıt, geçmiş, araç
  çağrısı, hafıza, kamera veya Owner işlemi sunmaz.

Kilitli Core test ortamında, depo kökünden:

```sh
PYTHONPATH=core/src python -m pytest -q core/tests/test_device_sessions.py core/tests/test_device_conversation.py
```

Gerçek HTTP provası iki ayrı istemciyi aynı loopback Core uygulamasına
bağlar. Türkçe dönüşü yerel, sentetik model sunucusu verir. İlk istemci
iptal edilir; ikincisinin sohbeti devam eder. Test ayrıca tarayıcı
başlıklarının, karışık anahtarların ve Owner yolunun reddedildiğini
kontrol eder. Gerçek cihaz, model kalitesi ve dış ağ kullanılmaz.

### Birden çok görevi aynı anda tamamla veya yeniden aç

Görev listeni açtıktan sonra uygun durumdaki 2–12 görevi seç, başlıkları incele ve onayla.
Dosya ve PostgreSQL depoları yalnızca etkin cihazın hesabında bütün seçimi tek işlemde uygular.
Bir görevin başlığı veya durumu bu sırada başka bir cihazda değişirse hiçbir görev güncellenmez.
Mevcut listeyi yeniden açıp seçimi yeniden oluştur. Bağlantı kesilirse AURA işlemi kendiliğinden
tekrarlamaz; sonucu listeden kontrol et. Bu işlem yalnızca kayıtlı durumları değiştirir, görevleri
çalıştırmaz ve ayrıcalıklı anahtar gerektirmez.

### Bir sohbet kaydının metnini düzelt

**Kaydı düzelt** ile kayıtlı soru ve yanıtı yerel taslakta değiştir. AURA ancak yeni metni
inceleyip **Düzeltilmiş kayıtla değiştir** dediğinde aynı hesabın paylaşılan kaydını değiştirir.
Önceki kayıt kimliği geçersiz olur; başka bir cihazın eski alıntı seçimi yeni metni sessizce
kullanamaz ve eski düzenleme yeni kaydın üzerine yazamaz. Yeni metni görmek için kayıtları
yeniden aç. Bu işlem sohbet geçmişini, cihaz anahtarını veya PostgreSQL rol izinlerini değiştirmez.

### Bas-konuşta ilk cümleyi erken dinle

**Yeni yanıtları sesli oku** ve **Bas-konuşta tamamlanan ilk cümleyi erken oku**
seçeneklerini bu sayfada ayrı ayrı aç. Yalnız açıkça gönderilen bas-konuş
yanıtında, geçit güvenle ayırabildiği ilk cümleyi yanıtın sonunu beklemeden
yerel ses hizmetine hazırlar. Kararsız noktalama olağan tamamlanmış-yanıt
yolunda kalır. İptal, gizleme veya anahtar değişiminde mevcut ses ve sıra
iptal edilir. Geçit yalnız aynı etkin cihaz için yayımladığı metin özetlerini
seslendirebilir. Akış kesilirse daha önce duyulan cümle geri alınamaz;
kalan kısım okunmaz. Bu seçenek ortam dinlemesi veya bir saniye garantisi değildir.

**Yeni bas-konuşta önceki sesli yanıtı kes** seçeneğini ayrıca açarsan yeni
bir basış, önceki bas-konuş yanıtını ve sesini durdurup aynı hareketle yeni
kayıt başlatır. Düğmenin dışına bırakmak veya Esc yeni kaydı göndermez.
Bu seçenek ortamı dinlemez ve yazılı taslakları silmez. Önceki model isteği
henüz sunucuda kapanmadıysa yeni metin taslakta kalır; kendiliğinden yeniden
gönderilmez.

### Türkçe konuşma modeli seçimi

Aynı sekiz sentetik Türkçe cümle ve aynı iki CPU iş parçacığıyla yapılan yerel
karşılaştırmada, varsayılan Tiny 40 referans sözcükte 13 düzenleme ve 604 ms
ortanca döküm süresi verdi; [sabitlenmiş Base sürümü](https://huggingface.co/Systran/faster-whisper-base/tree/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66)
14 düzenleme ve 878 ms verdi. Her iki model de iki sentetik uyandırma örneğinde
başlangıçtaki tam ifadeyi tanıyamadı. Beş benzer/uyandırma olmayan cümle de
eşleşmedi. Bu tek sentetik sesle yapılan çevrimdışı döküm karşılaştırmasıdır;
mikrofon, akustik uyandırma, gürültü, gerçek zamanlı gecikme veya üretim kabulü
değildir. Varsayılan model ve uyandırma eşikleri bu nedenle değiştirilmedi.

### Kayıt incelemesini kapat

**Kayıt görünümünü kapat** ile ekrandaki kayıtları, yerel arama metnini ve
sonraki mesaja eklenmeyi bekleyen alıntıları temizleyebilirsin. Bir kayıttan
geri getirilen taslak da temizlenir; bağımsız olarak yazdığın taslak kalır.
Bu işlem sunucuya istek göndermez, hesaptaki kayıtları silmez ve başlamış
bir işlemi iptal etmez.
