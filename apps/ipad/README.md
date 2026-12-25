# AURA iPad Swift Playground adayı

`AURA.swiftpm` önceki 0.3.4 mesaj kurtarma adayını tek kaynak paketinde birleştirir.
Ayrı paket kimliği mevcut pilotu değiştirmez. Türkçe cihaz içi dikte, geçici
eşleşme, kesinti ve iptalde metni boş taslağa geri alma korunur. Başka eşleşmenin
yanıtı yeni oturuma eklenmez. Ayarlanmamış ilk açılışta ağ bağlantısı kurulmaz.

```sh
python3 apps/ipad/scripts/package_candidate.py /tmp/AURA-iPad-0.3.4.zip
```

Arşivde tek `AURA.swiftpm` klasörü, altı Swift kaynağı ve mevcut görsel katalog
vardır. Anahtar veya bağlantı adresi eklenmez. Kaynak arşivi ve Swift sözdizimi
denetimi, iPad'de imzalı kurulum veya fiziksel kullanım kabulü değildir.
