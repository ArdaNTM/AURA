# Yerel tekrarlanabilir iş akışları

Araçlar panelinden yerel hesap ve gönderilmeyen metin taslağı adımlarını kaydet. Her adım için bir kimlik, kullanıcıya görünür ad, girdi adı ve varsa gereken önceki adımları yaz. Örneğin `toplam` adımı ile `18 + 24` girdisini hesaplat ve yalnız başarılı olursa metin taslağı adımına geç.

Tarif kaydı, yerel SQLite iş akışı deposunda sunucunun doğruladığı kullanıcıya aittir. Kaydedilenler tanım, adımlar ve girdi *adlarıdır*. Her çalıştırmada girdi değerleri yeniden verilir; değerler ve çıktı metni iş akışı geçmişine yazılmaz. Çalıştırma kaydı yalnız durum ve kimlik bilgisi tutar. Kullanıcı kayıtlı tarifi silebilir.

Her seferinde açık çalıştırma onayı gerekir. Kaydedilen tarifler zamanlanmaz ve arka planda başlamaz. Mevcut izinleri değiştiremez; kabuk, ağ, GitHub, dosya yazma, harici gönderim veya içe aktarılan kod çalıştırma yeteneği yoktur. SQLite dışındaki depolama yapılandırmalarında bu yerel tarif paneli çalıştırılmaz.
