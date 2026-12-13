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
