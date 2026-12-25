# AURA-078: gerçek sohbet arayüzü, sentetik görevler

Derlenmiş AURA arayüzünde Linux başsız Chromium ve korumalı yerel Vite geçidi üzerinden gerçek, kimlik doğrulamalı Core HTTP rotaları kullanıldı. Veri ve kullanıcı kimliği sentetikti; model çağrısı, gerçek gönderim, mikrofon, kamera veya fiziksel cihaz yoktu.

- Tek istekte 18 + 24 sonucu gösterildi, yalnız tarih istendi; geçersiz tarih davet üretmedi.
- Geçerli tarih, aynı konuşmada 42 dakikalık gönderilmemiş taslak üretti. Metin düzenlemesi ve yalnız tarih düzeltmesi çalıştı; düzenlenen metin ve süre korundu.
- İkinci senaryoda koşullu, yasak ve geri çekilmiş dış işlemler sohbetin adım dökümünde korundu. Ağ kaydı yalnız dört plan ve iki yerel taslak düzenleme çağrısı gösterdi; görev yürütme veya gönderim çağrısı yoktu.

Yeniden çalıştırma: `aura-ui` altında `npm run build`; sonra Core bağımlılıklarına ve Playwright'a sahip Python ortamında `python scripts/check-task-chat-browser.py --chromium <uyumlu Chromium>`. Test yalnız loopback erişimine izin verir. Bu kanıt AURA-077'nin mühürlü model kabulüne veya AURA-080'in fiziksel cihaz kabulüne eşdeğer değildir.
