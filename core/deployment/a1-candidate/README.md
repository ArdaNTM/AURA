# AURA-041: izole A1 hizmet adayı

Bu klasör üretim etkinleştirmesi değildir. İki taslak kullanıcı hizmeti ayrı
127.0.0.1 portları, ayrı bir model dizini ve ayrı Core durum dizini kullanır.
Bu depo Oracle’da oturum açmaz, model indirmez, hizmet kurmaz.

- A1 hedefi: 2 OCPU / 12 GiB. Tavanlar Core 0,5 CPU / 3 GiB; Ollama
  1,5 CPU / 7 GiB. Toplam tavan 2 CPU / 10 GiB; sistem için yaklaşık 2 GiB
  bırakır. Bu değerler kaynak bütçesidir, performans ölçümü değildir.
- Kullanıcı hizmetlerinin örnek çalışma kökü
  `~/.local/share/aura-a1-candidate` dizinidir. Ayrı, sahibi dışında erişime
  kapalı `models` ve `state` dizinleri ile önceden onaylanmış yerel çalışma
  bağımlılıkları gereklidir. Mevcut AURA veya Ollama kurulumunu işaret etmez.
- Yetki değişkenleri `~/.config/aura-a1-candidate/core.env` içinde sağlanır:
  `AURA_API_BEARER_TOKEN` ve `AURA_EVENT_STREAM_TOKEN`, ayrı, uzun
  alfasayısal değerler. Dizin modu 0700, dosya 0600. Örnek gerçek anahtar,
  dosya oluşturma veya otomatik kopyalama yok.
- Bakım veya çökme sonrası aynı izole SQLite yolu korunur; eksik veya
  güvensiz durum/yetki ayarı başlatmayı reddeder. Birden çok başarısız
  yeniden başlatma hızla sonlandırılır. Uygulama yalnız loopback dinler.
- Hizmetleri kopyalamak, etkinleştirmek veya Oracle’da başlatmak bu adayın
  parçası değildir. Cgroup uygulaması, gerçek A1 performansı ve üretim
  doğrulaması ayrı kabul gerektirir.

[Ollama yerel çalışma yapılandırması](https://docs.ollama.com/faq) ·
[systemd kaynak sınırları](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html)
