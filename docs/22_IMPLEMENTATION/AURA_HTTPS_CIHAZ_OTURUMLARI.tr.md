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
