# AURA yerel Türkçe sohbet demosu

Bu demo tarayıcıdan AURA’nın yalıtılmış metin uç noktasına kadar gerçek
istek–yanıt akışını gösterir. Uç nokta yalnızca yerel test sağlayıcısına bağlıdır;
gerçek model, konuşma geçmişi, hesap, araç ve Oracle bağlantısı yoktur. Normal
AURA kurulumunu veya Core ayarlarını değiştirmez.

AURA Core’un kilitli bağımlılık ortamı hazırsa depo kökünden çalıştır:

```sh
PYTHONPATH="$PWD/core/src" core/.venv/bin/python -B scripts/local_chat_demo/serve.py --demo
```

Terminalde yazan `http://127.0.0.1:5281/` adresini aynı bilgisayardaki tarayıcıda
aç. Örnek olarak **selam**, **yardım** veya **gizlilik** yaz. İsteğe bağlı
`--port 0` boş bir yerel port seçer. Durdurmak için terminalde Ctrl+C.

Sunucu yalnız sayısal loopback’te dinler; ayrı Core demo uygulamasında
tek bir sohbet yolu bulunur. Tarayıcı AURA oturum anahtarı veya Owner anahtarı
almaz. Sunucular mesajları diske yazmaz; sayfayı yenilemek ya da **Sohbeti
temizle** geçmişi temizler. Yazılı taslağı temizlemek için metin alanını boşalt.
Demo başka bir ağ arayüzüne, tünele veya ters vekile bağlanmak için değildir.
Telefon ekranı boyutunda yerel görünüm gerçek telefondan erişim anlamına gelmez.

## Mevcut yerel Core ile metin önizlemesi

Tek kullanıcılı ve güvendiğin bir bilgisayarda, Core’da bağımsız
`aura-chat-` sohbet anahtarını kullanan yalnızca yerel metin kanalını önceden
etkinleştir (bkz. terminal sohbet istemcisi `scripts/aura_device_chat.py`).
Bu işlemi web sunucusu yapmaz ve Core’u başlatmaz ya da değiştirmez. Ardından:

```sh
python3 -B scripts/local_chat_demo/preview.py --preview --core-port 8000
```

Ayrı sohbet anahtarını terminaldeki gizli alana yaz; **Owner anahtarını
kullanma**. Anahtarı komuta veya tarayıcıya girme. Terminalde yazan rastgele
`127.0.0.1` adresini aynı bilgisayardaki tarayıcıda aç. Gönder düğmesi tek
mesajı iletir; tekrar gönderme otomatik değildir. Tarayıcı anahtarı almaz.
Yanıtlar kullandığın model/ayarların sonucudur; önizleme mesajları diske
kaydetmez ancak Core/model log ayarlarını yönetmez. Beklemeyi bırakmak,
Core’da başlayıp devam eden bir çıkarımı iptal etmez.

İşin bitince terminalde Ctrl+C. Telefon/tablet erişimi, cihaz veya kullanıcı
kimliği, çok kullanıcılı bir sunucu, ters vekil, tünel ve LAN erişimi için
değildir. Aynı bilgisayardaki güvenmediğin kullanıcılar veya işlemler varsa
yalnız terminal istemcisini kullan. Sabit yanıtlı demo arşive girmez;
yalnızca bu isteğe bağlı önizleme ve gerekli dosyaları A1 kaynak paketinde bulunur.
